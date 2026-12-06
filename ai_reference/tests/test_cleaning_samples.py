"""Small independent examples for Spark normalization and regional policy."""
from decimal import Decimal
from pathlib import Path
import sys
import unittest

from pyspark.sql import Row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pipeline.clean_chargers import SCHEMA, classify_supply, normalize_charger_types
from pipeline.region_mapping import assign_chargers, read_references
from pipeline.spark_session import start_spark


class ReferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = start_spark()

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def test_raw_values_and_independent_error_reasons(self):
        raw = {"statId": "unit", "chgerId": "01", "lat": "NaN", "lng": "181", "output": "7.1234", "year": "1900",
               "statUpdDt": "20260230090102", "lastTsdt": "20261206190000", "lastTedt": "20261206180000",
               "nowTsdt": " ", "delYn": "N", "limitYn": "N", "stat": "9"}
        frame = self.spark.createDataFrame([raw], SCHEMA)
        data = classify_supply(normalize_charger_types(frame, "2026-12-06", "2026-12-06T19:59:27+09:00")).first()
        self.assertEqual(data.chgerId, "01")
        self.assertEqual(data.output, "7.1234")
        self.assertEqual(data.output_reason, "EXCESS_SCALE")
        self.assertEqual(data.lat_reason, "NON_FINITE")
        self.assertEqual(data.lng_reason, "COORDINATE_RANGE")
        self.assertEqual(data.year_reason, "YEAR_1900")
        self.assertEqual(data.statUpdDt_status, "PARSE_ERROR")
        self.assertEqual(data.lastTedt_reason, "END_BEFORE_START")
        self.assertEqual(data.nowTsdt_status, "MISSING")
        self.assertEqual((data.is_installed, data.is_public, data.is_available), (True, True, False))

    def test_output_requires_plain_decimal(self):
        expected = {
            "-1e2": ("PARSE_ERROR", "FORMAT_OR_TYPE_RANGE", None),
            "7.1234e0": ("PARSE_ERROR", "FORMAT_OR_TYPE_RANGE", None),
            "-1": ("INVALID_VALUE", "NEGATIVE_OUTPUT", None),
            "7.123": ("VALID", None, Decimal("7.123")),
        }
        raw = self.spark.createDataFrame([{"output": value} for value in expected], SCHEMA)
        cleaned = normalize_charger_types(raw, "2026-12-06", "2026-12-06T19:59:27+09:00")
        rows = cleaned.select("output", "output_status", "output_reason", "output_value").collect()
        actual = {row.output: (row.output_status, row.output_reason, row.output_value) for row in rows}
        self.assertEqual(actual, expected)

    def test_region_comparison_and_held_conflict(self):
        refs = read_references(ROOT.parent / "data" / "reference")
        sample = self.spark.createDataFrame([
            Row(zcode="41", zscode="41460", addr="경기도 용인시 기흥구 예시로 1"),
            Row(zcode="11", zscode="11500", addr="서울특별시 구로구 예시로 2"),
            Row(zcode="28", zscode="28125", addr="인천광역시 제물포구 예시로 3"),
        ])
        values = {row.zscode: (row.region_status, row.local_id) for row in assign_chargers(sample, self.spark, refs).collect()}
        self.assertEqual(values["41460"], ("LEVEL_DIFFERENCE", "sigungu_41460"))
        self.assertEqual(values["11500"], ("CONFLICT", None))
        self.assertEqual(values["28125"], ("MATCH", "incheon_jung_dong"))


if __name__ == "__main__":
    unittest.main()
