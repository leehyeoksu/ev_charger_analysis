"""Verify collector and dashboard behavior with local-only fixtures."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "collector"))
import collect_charger_status as status


XML = b"""<response><header><resultCode>00</resultCode><totalCount>1</totalCount>
<pageNo>1</pageNo><numOfRows>1</numOfRows></header>
<body><items><item><statId>testStation</statId><chgerId>01</chgerId><stat>2</stat></item></items></body>
</response>"""


class CollectorTest(unittest.TestCase):
    def test_writes_xml_reuses_saved_result_and_limits_retry(self):
        with TemporaryDirectory() as path:
            budget = Path(path)
            folder = budget / "run"
            folder.mkdir()
            session = Mock()
            failed = Mock(status_code=503)
            success = Mock(status_code=200)
            success.iter_content.return_value = [XML]
            first, second = Mock(), Mock()
            for context, response in ((first, failed), (second, success)):
                context.__enter__ = Mock(return_value=response)
                context.__exit__ = Mock(return_value=False)
            session.get.side_effect = [first, second]
            options = {"endpoint": status.ENDPOINT, "period": 5, "zcode": "11", "page_limit": 2}
            with patch.object(status, "sleep"):
                self.assertEqual(status.collect(folder, budget, "example-key", options, session), 0)
            self.assertEqual(session.get.call_count, 2)
            self.assertEqual((folder / "page_00001.xml").read_bytes(), XML)
            self.assertTrue((folder / "manifest.json").is_file())
            session.reset_mock()
            self.assertEqual(status.collect(folder, budget, "example-key", options, session), 0)
            session.get.assert_not_called()
            self.assertNotIn("example-key", (folder / "requests.jsonl").read_text(encoding="utf-8"))


def dashboard_fixture():
    counts = {"registered_evs": 10, "installed_chargers": 4, "public_chargers": 3, "available_chargers": 2}
    return {
        "summary": pd.DataFrame([{**counts, "stock_date": "2025-04-07", "charger_snapshot_date": "2026-12-06"}]),
        "regions": pd.DataFrame([{**counts, "region_id": "test", "region_name": "테스트 지역", "level": "sido",
                                 "province_name": "테스트 시도", "fast_chargers": 1, "slow_chargers": 2, "other_chargers": 1,
                                 "ev_per_charger": 2.5, "public_ratio": 0.75, "fast_chargers_per_1000_ev": 100.0}]),
        "trend": pd.DataFrame([{"month": "2025-01", "region_id": "national", "region_name": "전국",
                                "new_registrations": 2, "status": "정상"},
                               {"month": "2025-02", "region_id": "national", "region_name": "전국",
                                "new_registrations": None, "status": "미수신"}]),
        "quality": pd.DataFrame([{"check_name": "테스트 검사", "count": 0, "detail": "테스트 입력"}]),
    }


class DashboardTest(unittest.TestCase):
    def test_missing_database_explains_dependency(self):
        with TemporaryDirectory() as path, patch.dict("os.environ", {"EV_ANALYTICS_DB_PATH": str(Path(path) / "missing.db")}):
            app = AppTest.from_file(ROOT / "dashboard" / "app.py").run()
        self.assertFalse(app.exception)
        self.assertIn("DuckDB 결과 파일", app.info[0].value)

    def test_db_adapter_results_render_all_charts(self):
        with TemporaryDirectory() as path:
            fixture_path = Path(path) / "interface-test.duckdb"
            fixture_path.touch()
            reader = Mock(return_value=dashboard_fixture())
            adapter = SimpleNamespace(load_dashboard_data=reader)
            with patch.dict("os.environ", {"EV_ANALYTICS_DB_PATH": str(fixture_path)}):
                with patch.dict(sys.modules, {"database.dashboard_queries": adapter}):
                    app = AppTest.from_file(ROOT / "dashboard" / "app.py").run()
            reader.assert_called_once_with(fixture_path)
        self.assertFalse(app.exception)
        self.assertEqual(len(app.metric), 4)
        self.assertEqual(len(app.get("plotly_chart")), 4)
        self.assertEqual(len(app.dataframe), 3)


if __name__ == "__main__":
    unittest.main()
