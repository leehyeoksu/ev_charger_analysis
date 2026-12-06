"""Compute all ranking metrics in Spark and retain missing denominators."""
from pyspark.sql import Window, functions as F


def divide(numerator, denominator):
    denom = F.col(denominator)
    return F.when(denom > 0, F.try_divide(F.col(numerator), denom))


def analyze(comparison, stock_date, snapshot_date):
    frame = comparison.withColumns({
        "stock_date": F.to_date(F.lit(stock_date)),
        "charger_snapshot_date": F.to_date(F.lit(snapshot_date)),
        "ev_per_charger": divide("registered_evs", "installed_chargers"),
        "ev_per_public_charger": F.when(F.col("public_unconfirmed") == 0,
                                       divide("registered_evs", "public_chargers")),
        "public_ratio": F.when(F.col("public_unconfirmed") == 0, divide("public_chargers", "installed_chargers")),
        "restricted_ratio": F.when(F.col("public_unconfirmed") == 0, divide("restricted_chargers", "installed_chargers")),
        "instant_ratio": F.when(F.col("availability_unconfirmed") == 0, divide("available_chargers", "public_chargers")),
        "fast_ratio": divide("fast_chargers", "installed_chargers"),
        "fast_chargers_per_1000_ev": 1000 * divide("fast_chargers", "registered_evs"),
        "ev_per_fast_charger": divide("registered_evs", "fast_chargers"),
    })
    for metric, rank, ascending in (("ev_per_charger", "supply_rank", False),
                                     ("public_ratio", "access_rank", True),
                                     ("fast_chargers_per_1000_ev", "fast_rank", True)):
        column = F.col(metric)
        ordered = column.asc_nulls_last() if ascending else column.desc_nulls_last()
        frame = frame.withColumn(rank, F.when(column.isNotNull(), F.dense_rank().over(Window.partitionBy("level").orderBy(ordered))))
    return frame
