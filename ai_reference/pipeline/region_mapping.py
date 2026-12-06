"""Adapt existing official code comparisons to stable, disjoint region IDs."""
from dataclasses import dataclass
import csv
import json
import re

from pyspark.sql import functions as F


LEVELS = ("sido", "sigungu")


@dataclass(frozen=True)
class Region:
    local_id: str
    name: str
    province_id: str
    province_name: str


@dataclass(frozen=True)
class RegionReferences:
    official: dict
    stock_review: dict
    stock: dict
    chargers: dict


def read_references(reference):
    official = {}
    with (reference / "legal_dong_codes_20261206.txt").open(encoding="cp949") as stream:
        next(stream)
        for line in stream:
            code, name, status = line.rstrip("\r\n").split("\t")
            if code.endswith("00000") and status == "존재":
                official[code[:5]] = name

    comparison = {}
    with (reference / "ev_region_code_mapping_20261206.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = row["source"], row["sigungu_code"]
            value = row["comparison_region_id"], row["comparison_region_name"]
            if key in comparison and comparison[key] != value:
                raise ValueError(f"지역 매핑 키가 중복됩니다 {key}")
            comparison[key] = value

    review = json.loads((reference / "csv_region_name_review_20261206.json").read_text(encoding="utf-8"))
    review_by_name = {}
    for item in review["review"]:
        name = item["csv_region"]
        candidates = item["current_code_candidates"] or item["retired_same_name_codes"]
        if len(candidates) != 1 or name in review_by_name:
            raise ValueError(f"CSV 검토표의 지역 후보가 모호합니다 {name}")
        code = candidates[0]
        if code not in official and ("registration_csv", code) not in comparison:
            raise ValueError(f"폐지 지역의 비교 매핑이 없습니다 {name}")
        review_by_name[name] = (code, item["comparison_name"])

    canonical = {name: code for code, name in official.items()}
    province_names = {code[:2]: name for code, name in official.items() if " " not in name}

    def build_region(code, name, source):
        tokens = name.split()
        parent = code
        # A non-autonomous district has a named parent city in the official table.
        if len(tokens) == 3 and tokens[1].endswith("시") and tokens[2].endswith("구"):
            parent = canonical.get(" ".join(tokens[:2]), code)
        local_id, local_name = comparison.get((source, parent), (f"sigungu_{parent}", official.get(parent, name)))
        prefix = code[:2]
        province_id = "12" if prefix in {"12", "29", "46"} else prefix
        return Region(local_id, local_name, f"sido_{province_id}", province_names[province_id])

    stock = {name: build_region(code, canonical_name, "registration_csv")
             for name, (code, canonical_name) in review_by_name.items()}
    chargers = {code: build_region(code, name, "charger_api")
                for code, name in official.items() if " " in name or code == "36110"}
    return RegionReferences(official, review_by_name, stock, chargers)


def dimension_frame(spark, mapping, key_column):
    rows = [(key, region.local_id, region.name, region.province_id, region.province_name)
            for key, region in mapping.items()]
    return spark.createDataFrame(rows, f"{key_column} string, local_id string, local_name string, "
                                       "province_id string, province_name string")


def assign_chargers(dataframe, spark, refs):
    sigungu = {name: code for code, name in refs.official.items() if " " in name or code == "36110"}
    longest = sorted(sigungu, key=len, reverse=True)
    pattern = "^(" + "|".join(r"\Q" + name + r"\E" for name in longest) + ")"
    addresses = spark.createDataFrame([(name, sigungu[name]) for name in longest],
                                      "address_candidate string, address_code string")
    code_names = spark.createDataFrame(list(refs.official.items()), "zscode string, api_area_name string")
    address = F.trim(F.col("addr"))
    joined = (
        dataframe.withColumn("address_candidate", F.regexp_extract(address, pattern, 1))
        .join(F.broadcast(addresses), "address_candidate", "left")
        .join(F.broadcast(code_names), "zscode", "left")
    )
    missing_address = address.isNull() | (address == "")
    code_valid = F.col("api_area_name").isNotNull() & (F.substring("zscode", 1, 2) == F.col("zcode"))
    related = (
        F.col("address_candidate").startswith(F.concat(F.col("api_area_name"), F.lit(" "))) |
        F.col("api_area_name").startswith(F.concat(F.col("address_candidate"), F.lit(" ")))
    )
    status = (
        F.when(~F.coalesce(code_valid, F.lit(False)) | missing_address | F.col("address_code").isNull(), "UNKNOWN")
        .when(F.col("zscode") == F.col("address_code"), "MATCH")
        .when(related, "LEVEL_DIFFERENCE")
        .otherwise("CONFLICT")
    )
    result = joined.withColumn("region_status", status).withColumn(
        "region_reason",
        F.when(~F.coalesce(code_valid, F.lit(False)), "CODE_UNRESOLVED")
        .when(missing_address, "ADDRESS_MISSING")
        .when(F.col("address_code").isNull(), "ADDRESS_UNMATCHED")
        .when(F.col("region_status") == "LEVEL_DIFFERENCE", "OFFICIAL_PARENT")
        .when(F.col("region_status") == "CONFLICT", "CONFLICT_PENDING_ADDRESS_OR_BOUNDARY_REVIEW")
        .otherwise("ADDRESS_CODE_MATCH"),
    )
    # Retain candidate information, but only verified regions receive an analysis key.
    verified = F.col("region_status").isin("MATCH", "LEVEL_DIFFERENCE")
    return result.withColumn(
        "assignment_code",
        F.when(verified, F.when(F.length("address_candidate") < F.length("api_area_name"), F.col("address_code"))
               .otherwise(F.col("zscode"))),
    ).join(F.broadcast(dimension_frame(spark, refs.chargers, "assignment_code")), "assignment_code", "left")


def expand_levels(dataframe):
    """Produce one row per verified comparison level, always aggregate levels separately."""
    region = F.array(
        F.struct(F.lit("sigungu").alias("level"), F.col("local_id").alias("region_id"),
                 F.col("local_name").alias("region_name")),
        F.struct(F.lit("sido").alias("level"), F.col("province_id").alias("region_id"),
                 F.col("province_name").alias("region_name")),
    )
    return (dataframe.withColumn("_comparison", F.explode(region))
            .select("*", "_comparison.*").drop("_comparison").where(F.col("region_id").isNotNull()))
