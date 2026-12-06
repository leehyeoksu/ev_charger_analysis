"""Run the offline reference pipeline in the existing Spark environment."""
from pyspark.sql import SparkSession


def start_spark():
    spark = (
        SparkSession.builder.master("local[4]")
        .appName("EV Charging Gap - AI reference")
        .config("spark.driver.memory", "3g")
        .config("spark.driver.maxResultSize", "1g")
        .config("spark.sql.session.timeZone", "Asia/Seoul")
        .config("spark.sql.shuffle.partitions", "12")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("ERROR")
    return spark


def spark_path(path):
    # Spark's Windows local path parser accepts the original Unicode characters.
    return "file:///" + path.resolve().as_posix() if path.drive else path.resolve().as_uri()
