"""Clean verified monthly XML, preserving missing observations and ambiguous jurisdictions."""
import json
from pathlib import Path

from pyspark.sql import Window, functions as F

from pipeline.spark_session import spark_path


SCHEMA = "header struct<resultCode:string,resultMsg:string>, body struct<dtaCo:string>"


def clean_new_registrations(spark, folder):
    plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    if plan["fuel_code"] != "5":
        raise ValueError("Unexpected vehicle fuel code")
    files = sorted(folder.glob("*/*.xml"))
    # File names and the acquisition plan encode the original request dimensions.
    observed = (
        spark.read.format("xml").schema(SCHEMA).options(rowTag="response", mode="FAILFAST")
        .load([spark_path(file) for file in files])
        .withColumn("source_file", F.input_file_name())
        .select(
            F.to_date(F.concat(F.regexp_extract("source_file", r"/(\d{4}-\d{2})/[^/]+$", 1), F.lit("-01"))).alias("month"),
            F.when(F.col("source_file").endswith("/national.xml"), "national")
             .otherwise(F.regexp_extract("source_file", r"/region_(\d{2})\.xml$", 1)).alias("region_id"),
            F.col("header.resultCode").alias("result_code"),
            F.col("body.dtaCo").alias("count_raw"),
        )
        .withColumn("reported_new_registrations",
                    F.when(F.col("count_raw").rlike(r"^[0-9]+$"), F.col("count_raw").try_cast("long")))
    )
    regions = {"national": "전국", **{f"{int(code):02}": name for code, name in plan["region_codes"].items()}}
    region_frame = spark.createDataFrame(list(regions.items()), "region_id string, region_name string")
    rows = [(f"{year:04}-{month:02}-01",) for year in range(2025, 2027) for month in range(1, 13)
            if plan["first_month"] <= f"{year:04}-{month:02}" <= plan["last_month"]]
    grid = spark.createDataFrame(rows, "month string").withColumn("month", F.to_date("month")).crossJoin(region_frame)
    status = (F.when(F.col("result_code").isNull(), "MISSING")
              .when((F.col("result_code") != "00") | F.col("reported_new_registrations").isNull(), "INVALID")
              .when((F.col("region_id") == "05") & (F.col("month") >= F.lit("2026-07-01")), "JURISDICTION_UNCONFIRMED")
              .otherwise("OK"))
    clean = (grid.join(observed, ["month", "region_id"], "left")
             .withColumn("status", status)
             .withColumn("new_registrations", F.when(F.col("status") == "OK", F.col("reported_new_registrations")))
             .withColumn("fuel_code", F.lit("5")))
    window = Window.partitionBy("region_id").orderBy("month")
    return clean.withColumn("month_over_month",
                            F.try_divide(F.col("new_registrations") - F.lag("new_registrations").over(window),
                                         F.lag("new_registrations").over(window)))
