"""AI reference Spark cleaning. All 37 input fields survive with their original values."""
from pyspark.sql import functions as F, types as T

from pipeline.spark_session import spark_path


FIELDS = """statNm statId chgerId chgerType addr addrDetail location lat lng useTime busiId bnm busiNm busiCall
stat statUpdDt lastTsdt lastTedt nowTsdt powerType output method zcode zscode kind kindDetail parkingFree note
limitYn limitDetail delYn delDetail trafficYn year floorNum floorType maker""".split()
SCHEMA = T.StructType([T.StructField(name, T.StringType()) for name in FIELDS])
TIMES = ("statUpdDt", "lastTsdt", "lastTedt", "nowTsdt")
TYPES = {"lat": "double", "lng": "double", "output": "decimal(10,3)", "year": "int",
         **{field: "timestamp" for field in TIMES}}
# The guide labels 02 and 08 slow and identifies the fast DC standards in the fast group.
# AC3-phase-only and NACS-only are connector descriptions without an unambiguous speed here.
FAST = ("01", "03", "04", "05", "06", "10")
SLOW = ("02", "08")


def read_chargers(spark, pages):
    return (
        spark.read.format("xml").schema(SCHEMA)
        .options(rowTag="item", mode="FAILFAST", encoding="UTF-8", inferSchema="false", ignoreSurroundingSpaces="false")
        .load([spark_path(page) for page in pages])
        .withColumn("source_file", F.regexp_extract(F.input_file_name(), r"([^/]+)$", 1))
    )


def normalize_charger_types(frame, snapshot_date, collected_at):
    columns = {name: F.trim(F.col(name)) for name in TYPES}
    parsed = {
        name: F.when(value.rlike(r"^\d{14}$"), F.try_to_timestamp(value, F.lit("yyyyMMddHHmmss")))
        if name in TIMES else value.try_cast(TYPES[name])
        for name, value in columns.items()
    }
    # Spark's Decimal cast also accepts scientific notation. The source format is plain decimal.
    plain_output = columns["output"].rlike(r"^[+-]?(?:\d+\.?\d*|\.\d+)$")
    parsed["output"] = F.when(plain_output, parsed["output"])
    stage = frame.withColumns({f"_parsed_{name}": value for name, value in parsed.items()})
    now = F.to_timestamp(F.lit(collected_at))
    reversed_times = F.col("_parsed_lastTedt") < F.col("_parsed_lastTsdt")
    output = {}
    for name, raw in columns.items():
        value = F.col(f"_parsed_{name}")
        issues = []
        if name in ("lat", "lng"):
            bound = 90 if name == "lat" else 180
            issues = [(F.isnan(value) | (F.abs(value) == float("inf")), "NON_FINITE"),
                      ((F.abs(value) > bound) & (F.abs(value) != float("inf")) & ~F.isnan(value), "COORDINATE_RANGE")]
        elif name == "output":
            # Inspect the source before DecimalType can round extra digits.
            issues = [(plain_output & raw.rlike(r"^-.*[1-9]"), "NEGATIVE_OUTPUT"),
                      (plain_output & raw.rlike(r"\.\d{4,}$"), "EXCESS_SCALE")]
        elif name == "year":
            issues = [(value == 1900, "YEAR_1900")]
        else:
            issues = [(value > now, "AFTER_COLLECTION")]
            if name == "lastTedt":
                issues.append((reversed_times, "END_BEFORE_START"))

        reasons = F.concat_ws("|", *[F.when(test, reason) for test, reason in issues])
        missing = raw.isNull() | (raw == "")
        flag = (F.when(missing, "MISSING").when(reasons != "", "INVALID_VALUE")
                .when(value.isNull(), "PARSE_ERROR").otherwise("VALID"))
        output[f"{name}_status"] = flag
        output[f"{name}_reason"] = F.when(reasons != "", reasons).when(flag == "PARSE_ERROR", "FORMAT_OR_TYPE_RANGE")
        output[f"{name}_value"] = F.when(flag == "VALID", value)
    return (
        stage.withColumns(output).drop(*[f"_parsed_{name}" for name in TYPES])
        .withColumn("snapshot_date", F.to_date(F.lit(snapshot_date)))
    )


def classify_supply(frame):
    delete = F.upper(F.trim("delYn"))
    limit = F.upper(F.trim("limitYn"))
    stat = F.trim("stat")
    installed = F.when(delete == "N", True).when(delete == "Y", False)
    public = F.when(~installed, False).when(installed & (limit == "N"), True).when(installed & (limit == "Y"), False)
    instant = F.when(~public, False).when(public & (stat == "2"), True).when(public & stat.isin("0", "1", "3", "4", "5", "9"), False)
    speed = F.when(F.col("chgerType").isin(*FAST), "fast").when(F.col("chgerType").isin(*SLOW), "slow").otherwise("unknown")
    return frame.withColumns({"is_installed": installed, "is_public": public, "is_available": instant,
                              "is_restricted": F.when(installed & (limit == "Y"), True).when(installed & (limit == "N"), False),
                              "speed_group": speed})
