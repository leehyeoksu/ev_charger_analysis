"""Validate vehicle stock from the 2025 CP949 snapshot and preserve exceptions."""
from pyspark.sql import functions as F

from pipeline.region_mapping import dimension_frame
from pipeline.spark_session import spark_path


HEADERS = {"시군구별": "source_region", "연료별": "source_fuel", "용도별": "source_use",
           "승용": "passenger_raw", "승합": "bus_raw", "화물": "truck_raw",
           "특수": "special_raw", "계": "total_raw"}
NUMERIC = ("passenger", "bus", "truck", "special", "total")


def clean_vehicle_stock(spark, csv_path, refs):
    csv_session = spark.newSession()
    csv_session.conf.set("spark.sql.legacy.javaCharsets", "true")
    raw = csv_session.read.options(header="true", encoding="MS949", inferSchema="false", mode="FAILFAST").csv(spark_path(csv_path))
    if set(raw.columns) != set(HEADERS):
        raise ValueError("Unexpected headers in the vehicle stock CSV")
    raw = raw.select(*[F.col(label).alias(name) for label, name in HEADERS.items()])
    converted = raw.withColumns({name: F.when(F.trim(F.col(name + "_raw")).rlike(r"^[0-9]+$"),
                                              F.trim(F.col(name + "_raw")).try_cast("long")) for name in NUMERIC})
    mapping = dimension_frame(spark, refs.stock, "source_region")
    code_table = spark.createDataFrame([(name, code, label) for name, (code, label) in refs.stock_review.items()],
                                       "source_region string, source_sigungu_code string, official_region_name string")
    subtotal = F.col("passenger") + F.col("bus") + F.col("truck") + F.col("special")
    status = (
        F.when(F.col("local_id").isNull(), "UNMAPPED")
        .when(F.col("total").isNull() | subtotal.isNull() | (F.col("total") != subtotal)
              | (F.col("source_fuel") != "전기") | ~F.col("source_use").isin("사업용", "비사업용"), "INVALID")
        .when(F.col("source_sigungu_code") == "47840", "SEONGJU_OVERLAP_UNCONFIRMED")
        .when(F.col("source_sigungu_code") == "41190", "BUCHEON_CITY_ONLY")
        .otherwise("OK")
    )
    return (converted.join(F.broadcast(mapping), "source_region", "left")
            .join(F.broadcast(code_table), "source_region", "left")
            .withColumn("stock_status", status)
            .withColumn("stock_date", F.to_date(F.lit("2025-04-07"))))
