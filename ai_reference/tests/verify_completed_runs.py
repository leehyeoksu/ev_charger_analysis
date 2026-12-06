"""Verify actual persisted data, public UI rendering, and rerun consistency."""
import argparse
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch

import duckdb
from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from database.load import KEYS, VIEWS
from database.query import dashboard_data


def check_run(run):
    assert (run / "SUCCESS").is_file(), f"Incomplete run: {run}"
    result = json.loads((run / "validation.json").read_text(encoding="utf-8"))
    assert result["originals_unchanged"] and not result["differences"]
    path = run / "ev_charging.duckdb"
    frames = dashboard_data(path)
    summary = frames["summary"].iloc[0]
    assert (summary.installed_chargers, summary.public_chargers, summary.available_chargers) == (528488, 188283, 145285)
    assert summary.station_count == 101691
    assert len(frames["trend"]) == 414
    assert frames["trend"].query("status == 'MISSING'")["new_registrations"].isna().all()
    assert frames["trend"].query("status == 'JURISDICTION_UNCONFIRMED'")["new_registrations"].isna().all()
    assert all(result["rankings"].get(question) for question in ("Q1", "Q2", "Q3"))
    with duckdb.connect(str(path), read_only=True) as conn:
        assert conn.execute("SELECT count(*) FROM chargers_clean WHERE region_status = 'CONFLICT' AND local_id IS NOT NULL").fetchone() == (0,)
        assert conn.execute("SELECT count(*) FROM region_comparison WHERE region_id = 'sigungu_47840' AND registered_evs IS NULL").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM region_comparison WHERE region_id = 'sigungu_41190' AND registered_evs IS NULL").fetchone() == (1,)
        assert conn.execute("SELECT count(*) FROM chargers_clean WHERE statId='ME174013' AND chgerId='01'").fetchone() == (1,)
    with patch.dict(os.environ, {"EV_REFERENCE_DB_PATH": str(path)}):
        screen = AppTest.from_file(ROOT / "dashboard" / "app.py", default_timeout=30).run()
    assert not screen.exception, [item.message for item in screen.exception]
    assert len(screen.tabs) == 6
    assert len(screen.get("plotly_chart")) >= 7
    assert {"528,488기", "188,283기", "145,285기"}.issubset({item.value for item in screen.metric})
    print(f"PASS {run.name}: reopened DuckDB and 6 Streamlit tabs with real data.")
    return result


def compare_databases(first, second):
    table_keys = {**KEYS, "run_metadata": ("key",)}
    expected_objects = {("main", table, "BASE TABLE") for table in table_keys}
    expected_objects.update(("main", view, "VIEW") for view in VIEWS)
    metadata_queries = {
        "column schemas": """SELECT table_schema, table_name, ordinal_position, column_name,
                                    data_type, is_nullable, column_default
                             FROM information_schema.columns WHERE table_catalog = ? ORDER BY 1, 2, 3""",
        "key constraints": """SELECT schema_name, table_name, constraint_type, constraint_text
                              FROM duckdb_constraints() WHERE database_name = ? ORDER BY ALL""",
        "indexes": """SELECT schema_name, table_name, index_name, sql
                      FROM duckdb_indexes() WHERE database_name = ? ORDER BY ALL""",
        "view definitions": """SELECT schema_name, view_name, sql FROM duckdb_views()
                               WHERE database_name = ? AND NOT internal ORDER BY ALL""",
    }
    differences = {}
    compared_rows = 0
    with duckdb.connect() as conn:
        conn.execute("SET threads = 2")
        for catalog, path in (("first_run", first), ("second_run", second)):
            conn.execute(f"ATTACH (?) AS {catalog} (READ_ONLY)", [str(path)])
            objects = set(conn.execute(
                "SELECT table_schema, table_name, table_type FROM information_schema.tables WHERE table_catalog = ?",
                [catalog],
            ).fetchall())
            if objects != expected_objects:
                raise AssertionError(f"{catalog}: missing {expected_objects - objects}, unexpected {objects - expected_objects}")
        for label, sql in metadata_queries.items():
            if conn.execute(sql, ["first_run"]).fetchall() != conn.execute(sql, ["second_run"]).fetchall():
                raise AssertionError(f"Rerun differs: {label}")

        for table, keys in table_keys.items():
            join_keys = ", ".join(f'"{key}"' for key in keys)
            # Keep full charger rows in smaller joins. Both sides use the same key partition.
            partitions = 8 if table == "chargers_clean" else 1
            where = " WHERE hash(statId) % 8 = ?" if partitions > 1 else ""
            sql = f"""SELECT count(*), count(*) FILTER (WHERE a IS DISTINCT FROM b)
                      FROM (SELECT * FROM first_run.main."{table}"{where}) AS a
                      FULL OUTER JOIN (SELECT * FROM second_run.main."{table}"{where}) AS b USING ({join_keys})"""
            different_rows = 0
            for bucket in range(partitions):
                rows, different = conn.execute(sql, [bucket, bucket] if where else []).fetchone()
                compared_rows += rows
                different_rows += different
            if different_rows:
                differences[table] = different_rows
    if differences:
        raise AssertionError(f"Different or unmatched rows by table: {differences}")
    print(f"PASS exact database comparison: {len(table_keys)} tables, {compared_rows:,} rows, "
          f"{len(VIEWS)} view definitions, matching keys and schemas.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    result = check_run(args.run.resolve())
    if args.compare:
        second = check_run(args.compare.resolve())
        compare_databases(args.run.resolve() / "ev_charging.duckdb", args.compare.resolve() / "ev_charging.duckdb")
        for key in ("stats", "rankings", "tables"):
            assert result[key] == second[key], f"Rerun differs: {key}"
        assert (args.run / "source_hashes.json").read_bytes() == (args.compare / "source_hashes.json").read_bytes()
        print("PASS repeated run: identical input hashes, metrics, rankings and table fingerprints.")


if __name__ == "__main__":
    main()
