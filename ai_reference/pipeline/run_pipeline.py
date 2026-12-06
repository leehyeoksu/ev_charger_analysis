"""Build the local learning reference from preserved inputs."""
import json
from pathlib import Path

import pyarrow.parquet as pq
from pyspark.sql import functions as F

from database.load import load_database
from database.query import rankings
from pipeline.analysis import analyze
from pipeline.build_region_comparison import build_comparison, supply_expressions
from pipeline.clean_chargers import FIELDS, TYPES, classify_supply, normalize_charger_types, read_chargers
from pipeline.clean_new_registrations import clean_new_registrations
from pipeline.clean_vehicle_stock import clean_vehicle_stock
from pipeline.input_snapshot import evidence, validate_inputs
from pipeline.region_mapping import assign_chargers, read_references
from pipeline.spark_session import spark_path, start_spark


EXPECTED = {
    "raw_chargers": 532442, "charger_keys": 532442, "raw_stations": 101691,
    "installed": 528488, "public": 188283, "immediate": 145285, "deleted": 3954,
    "address_missing": 1, "power_type_missing": 532442, "level_difference": 97981,
    "region_conflict": 432, "region_exact": 402572, "region_unknown": 31457,
    "output_missing": 57, "year_1900": 2, "statUpdDt_missing": 2623,
    "lastTsdt_missing": 18002, "lastTedt_missing": 16204, "nowTsdt_missing": 407683,
    "stock_rows": 508, "stock_regions": 254, "stock_invalid": 0,
    "registration_reported": 409, "registration_missing": 5, "registration_unconfirmed": 5,
    "registration_national": 23, "registration_invalid": 0,
}


def charge_checks(chargers):
    checks = [
        F.count("*").alias("raw_chargers"), F.count_distinct("statId", "chgerId").alias("charger_keys"),
        F.count_distinct("statId").alias("raw_stations"),
        F.count_if(F.col("is_installed")).alias("installed"),
        F.count_if(F.col("is_public")).alias("public"),
        F.count_if(F.col("is_available")).alias("immediate"),
        F.count_if(F.col("delYn") == "Y").alias("deleted"),
        F.count_if(F.col("region_reason") == "ADDRESS_MISSING").alias("address_missing"),
        F.count_if(F.col("powerType").isNull() | (F.trim("powerType") == "")).alias("power_type_missing"),
        F.count_if(F.col("region_status") == "LEVEL_DIFFERENCE").alias("level_difference"),
        F.count_if(F.col("region_status") == "CONFLICT").alias("region_conflict"),
        F.count_if(F.col("region_status") == "MATCH").alias("region_exact"),
        F.count_if(F.col("region_status") == "UNKNOWN").alias("region_unknown"),
        F.count_if(F.col("year_reason") == "YEAR_1900").alias("year_1900"),
        F.count_if(F.col("local_id").isNull()).alias("region_unassigned"),
        F.count_if(F.col("is_installed") & F.col("local_id").isNull()).alias("installed_unassigned"),
        F.count_if(F.col("is_public") & F.col("local_id").isNull()).alias("public_unassigned"),
        F.count_if(F.col("is_available") & F.col("local_id").isNull()).alias("immediate_unassigned"),
        F.count_if((F.col("statId") == "ME174013") & (F.col("chgerId") == "01")).alias("leading_zero_sample"),
    ]
    for field in TYPES:
        for status in ("MISSING", "PARSE_ERROR", "INVALID_VALUE", "VALID"):
            checks.append(F.count_if(F.col(f"{field}_status") == status).alias(f"{field}_{status.lower()}"))
    result = chargers.agg(*checks).first().asDict()
    for field in TYPES:
        states = sum(result[f"{field}_{status}"] for status in ("missing", "parse_error", "invalid_value", "valid"))
        if states != result["raw_chargers"]:
            raise ValueError(f"Field states did not account for all input rows {field}")
    return result


def write_spark_frame(spark, frame, name, directory, exports):
    path = directory / f"{name}.parquet"
    # Windows Hadoop requires a native winutils executable for its file committer.
    # Spark performs the computation. Arrow only serializes the typed local result.
    arrow_table = frame.toArrow()
    pq.write_table(arrow_table, path, compression="zstd", row_group_size=40_000)
    print(f"PARQUET {name}: {arrow_table.num_rows:,}", flush=True)
    exports[name] = path
    return spark.read.parquet(spark_path(path))


def quality_frame(spark, stats):
    items = [(name, int(value), f"원본 기준 {EXPECTED[name]:,}" if name in EXPECTED else "참고 구현 실행 결과")
             for name, value in sorted(stats.items()) if isinstance(value, int)]
    return spark.createDataFrame(items, "check_name string, count long, detail string")


def compare_totals(comparison, stats):
    indicators = {"installed": "installed_chargers", "public": "public_chargers", "immediate": "available_chargers"}
    results = comparison.groupBy("level").agg(
        F.count("*").alias("regions"), F.count_distinct("region_id").alias("unique"),
        F.count_if(F.col("match_status") == "MATCHED").alias("matched"),
        F.count_if(F.col("match_status") == "STOCK_ONLY").alias("stock_only"),
        F.count_if(F.col("match_status") == "CHARGERS_ONLY").alias("chargers_only"),
        F.sum("stock_rows").alias("stock_rows"), F.sum("stock_raw_subtotal").alias("stock_raw_total"),
        *[F.sum(field).alias(field) for field in indicators.values()],
    ).collect()
    if {row.level for row in results} != {"sido", "sigungu"}:
        raise ValueError("Both comparison levels must be present")
    for row in results:
        if row.regions != row.unique:
            raise ValueError(f"Duplicate join key for {row.level}")
        if row.stock_rows != stats["stock_rows"] or row.stock_raw_total != stats["raw_registered_evs"]:
            raise ValueError(f"Stock totals changed in the {row.level} join")
        for metric, field in indicators.items():
            if row[field] + stats[metric + "_unassigned"] != stats[metric]:
                raise ValueError(f"Join lost assigned counts for {row.level} {metric}")
        for name in ("regions", "matched", "stock_only", "chargers_only"):
            stats[f"join_{row.level}_{name}"] = row[name]


def mapping_export(spark, refs):
    rows = [(source, key, region.local_id, region.name, region.province_id, region.province_name)
            for source, entries in (("registration_csv", refs.stock), ("charger_api", refs.chargers))
            for key, region in entries.items()]
    return spark.createDataFrame(rows, "source string, source_code string, comparison_region_id string, "
                                      "comparison_region_name string, province_id string, province_name string")


def build(project, output):
    print("Checking preserved inputs and manifests", flush=True)
    pages, stock_csv, registration_folder, collected_at, paths = validate_inputs(project)
    original = evidence(project, paths)
    refs = read_references(project / "data/reference")
    parquet_dir = output / "parquet"
    parquet_dir.mkdir(parents=True)
    snapshot_date = collected_at[:10]
    stock_date = "2025-04-07"
    exports = {}
    spark = start_spark()
    try:
        raw = read_chargers(spark, pages)
        print("Spark charger cleaning", flush=True)
        clean = assign_chargers(classify_supply(normalize_charger_types(raw, snapshot_date, collected_at)), spark, refs)
        chargers = write_spark_frame(spark, clean, "chargers_clean", parquet_dir, exports)
        if any(chargers.schema[name].dataType.simpleString() != "string" for name in FIELDS):
            raise ValueError("A raw charger field was lost or converted")
        stats = charge_checks(chargers)

        print("Spark vehicle stock and monthly registrations", flush=True)
        stock = write_spark_frame(spark, clean_vehicle_stock(spark, stock_csv, refs), "vehicle_stock_clean", parquet_dir, exports)
        stock_checks = stock.agg(
            F.count("*").alias("stock_rows"), F.count_distinct("source_region").alias("stock_regions"),
            F.count_if(F.col("stock_status").isin("INVALID", "UNMAPPED")).alias("stock_invalid"),
            F.count_if(F.col("stock_status") != "OK").alias("stock_pending_rows"),
            F.sum("total").alias("raw_registered_evs"),
            F.sum(F.when(F.col("stock_status") == "OK", F.col("total"))).alias("verified_stock_subtotal"),
        ).first().asDict()
        stats.update(stock_checks)
        trend = write_spark_frame(spark, clean_new_registrations(spark, registration_folder),
                                  "new_registrations_clean", parquet_dir, exports)
        stats.update(trend.agg(
            F.count("reported_new_registrations").alias("registration_reported"),
            F.count_if(F.col("status") == "MISSING").alias("registration_missing"),
            F.count_if(F.col("status") == "JURISDICTION_UNCONFIRMED").alias("registration_unconfirmed"),
            F.count_if(F.col("status") == "INVALID").alias("registration_invalid"),
            F.count_if(F.col("region_id") == "national").alias("registration_national"),
        ).first().asDict())
        comparison = write_spark_frame(spark, build_comparison(chargers, stock), "region_comparison", parquet_dir, exports)
        compare_totals(comparison, stats)
        write_spark_frame(spark, analyze(comparison, stock_date, snapshot_date), "regional_analysis", parquet_dir, exports)
        write_spark_frame(spark, mapping_export(spark, refs), "region_mapping", parquet_dir, exports)
        overview = chargers.agg(*supply_expressions()).withColumns({
            "stock_date": F.to_date(F.lit(stock_date)), "charger_snapshot_date": F.to_date(F.lit(snapshot_date)),
            "registered_evs": F.lit(stats["raw_registered_evs"]).cast("long"),
            "verified_stock_subtotal": F.lit(stats["verified_stock_subtotal"]).cast("long"),
        })
        write_spark_frame(spark, overview, "overview_summary", parquet_dir, exports)
        distribution = (chargers.where(F.col("is_installed")).withColumn("stat", F.coalesce("stat", F.lit("UNKNOWN")))
                        .groupBy("stat").agg(F.count("*").alias("charger_count")))
        write_spark_frame(spark, distribution, "charger_status_distribution", parquet_dir, exports)
        write_spark_frame(spark, quality_frame(spark, stats), "data_quality_summary", parquet_dir, exports)
    finally:
        spark.stop()

    differences = {name: {"expected": value, "actual": stats.get(name)}
                   for name, value in EXPECTED.items() if stats.get(name) != value}
    if stats["leading_zero_sample"] != 1:
        differences["leading_zero_sample"] = {"expected": 1, "actual": stats["leading_zero_sample"]}
    if evidence(project, paths) != original:
        raise ValueError("An input changed during the run")
    (output / "source_hashes.json").write_text(json.dumps(original, indent=2, ensure_ascii=False), encoding="utf-8")
    database = output / "ev_charging.duckdb"
    print("Loading and reopening DuckDB", flush=True)
    tables = load_database(database, exports, {"stock_date": stock_date, "snapshot_date": snapshot_date,
                                                "collected_at": collected_at, "source": "AI learning reference"})
    summary = {"input_files": len(original), "originals_unchanged": True, "stats": stats, "tables": tables,
               "rankings": rankings(database), "differences": differences}
    (output / "validation.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    if differences:
        raise ValueError(f"Baseline differences recorded in validation.json: {differences}")
    (output / "SUCCESS").touch(exist_ok=False)
    return summary
