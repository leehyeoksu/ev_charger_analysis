"""Full-outer join of one row per comparable administrative region."""
from pyspark.sql import functions as F

from pipeline.region_mapping import expand_levels


KEYS = ["level", "region_id"]
SUPPLY_COLS = ("installed_chargers", "public_chargers", "available_chargers",
               "restricted_chargers", "fast_chargers", "slow_chargers", "other_chargers")


def supply_expressions():
    return [
        F.count("*").alias("charger_rows"),
        F.count_distinct("statId").alias("station_count"),
        F.count_if(F.col("is_installed")).alias("installed_chargers"),
        F.count_if(F.col("is_public")).alias("public_chargers"),
        F.count_if(F.col("is_available")).alias("available_chargers"),
        F.count_if(F.col("is_restricted")).alias("restricted_chargers"),
        F.count_if(F.col("is_installed") & (F.col("speed_group") == "fast")).alias("fast_chargers"),
        F.count_if(F.col("is_installed") & (F.col("speed_group") == "slow")).alias("slow_chargers"),
        F.count_if(F.col("is_installed") & (F.col("speed_group") == "unknown")).alias("other_chargers"),
        F.count_if(F.col("is_installed") & F.col("is_public").isNull()).alias("public_unconfirmed"),
        F.count_if(F.col("is_public") & F.col("is_available").isNull()).alias("availability_unconfirmed"),
    ]


def build_comparison(chargers, stock):
    charger_regions = expand_levels(chargers).groupBy(*KEYS).agg(
        F.first("region_name").alias("charger_region_name"),
        F.first("province_name").alias("charger_province_name"),
        *supply_expressions(),
    )
    stock_regions = expand_levels(stock).groupBy(*KEYS).agg(
        F.first("region_name").alias("stock_region_name"),
        F.first("province_name").alias("stock_province_name"),
        F.count("*").alias("stock_rows"),
        F.count_if(F.col("stock_status") != "OK").alias("stock_pending_rows"),
        F.sum(F.when(F.col("stock_status") == "OK", F.col("total"))).alias("stock_confirmed_subtotal"),
        F.sum("total").alias("stock_raw_subtotal"),
    ).withColumn("registered_evs", F.when(F.col("stock_pending_rows") == 0, F.col("stock_confirmed_subtotal")))

    combined = charger_regions.join(stock_regions, KEYS, "full_outer")
    return combined.withColumns({
        "region_name": F.coalesce("stock_region_name", "charger_region_name"),
        "province_name": F.coalesce("stock_province_name", "charger_province_name"),
        "match_status": F.when(F.col("charger_rows").isNull(), "STOCK_ONLY")
                         .when(F.col("stock_rows").isNull(), "CHARGERS_ONLY").otherwise("MATCHED"),
    }).drop("stock_region_name", "charger_region_name", "stock_province_name", "charger_province_name")
