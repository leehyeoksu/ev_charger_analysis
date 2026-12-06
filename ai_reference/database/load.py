"""Load Spark-exported Parquet transactionally and independently reopen the database."""
from pathlib import Path
from uuid import uuid4

import duckdb


KEYS = {
    "chargers_clean": ("snapshot_date", "statId", "chgerId"),
    "vehicle_stock_clean": ("stock_date", "source_region", "source_fuel", "source_use"),
    "new_registrations_clean": ("month", "region_id", "fuel_code"),
    "region_mapping": ("source", "source_code"),
    "region_comparison": ("level", "region_id"),
    "regional_analysis": ("level", "region_id"),
    "data_quality_summary": ("check_name",),
    "overview_summary": ("stock_date", "charger_snapshot_date"),
    "charger_status_distribution": ("stat",),
}
VIEWS = {
    "regional_supply_analysis": "regional_analysis",
    "regional_accessibility_analysis": "regional_analysis",
    "regional_fast_charger_analysis": "regional_analysis",
    "monthly_registration_analysis": "new_registrations_clean",
}
TYPE_CONTRACT = {
    "chargers_clean": {"statId": "VARCHAR", "chgerId": "VARCHAR", "lat_value": "DOUBLE",
                       "output_value": "DECIMAL(10,3)", "year_value": "INTEGER",
                       "snapshot_date": "DATE", "statUpdDt_value": "TIMESTAMP WITH TIME ZONE"},
    "vehicle_stock_clean": {"total": "BIGINT", "stock_date": "DATE"},
    "new_registrations_clean": {"month": "DATE", "new_registrations": "BIGINT"},
    "regional_analysis": {"registered_evs": "BIGINT", "installed_chargers": "BIGINT", "public_ratio": "DOUBLE"},
}


def fingerprint(connection, table, parquet=None):
    if parquet is None:
        relation, params = f'"{table}"', []
    else:
        relation, params = "read_parquet(?)", [str(parquet)]
    return connection.execute(f"SELECT COUNT(*), bit_xor(hash(t)) FROM {relation} t", params).fetchone()


def load_database(destination, exports, metadata):
    if destination.exists():
        raise FileExistsError(destination)
    temporary = destination.with_name(f".{destination.stem}-{uuid4().hex}.duckdb")
    expected = {}
    with duckdb.connect(str(temporary)) as conn:
        conn.execute("BEGIN")
        try:
            conn.execute(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
            conn.executemany("INSERT INTO run_metadata VALUES (?, ?)", list(metadata.items()))
            for name, keys in KEYS.items():
                parquet = exports[name]
                expected[name] = fingerprint(conn, name, parquet)
                conn.execute(f'CREATE TABLE "{name}" AS SELECT * FROM read_parquet(?)', [str(parquet)])
                key_sql = ", ".join(f'"{key}"' for key in keys)
                null_predicate = " OR ".join(f'"{key}" IS NULL' for key in keys)
                if conn.execute(f'SELECT count(*) FROM "{name}" WHERE {null_predicate}').fetchone()[0]:
                    raise ValueError(f"{name} has a null key")
                conn.execute(f'CREATE UNIQUE INDEX "{name}_key" ON "{name}" ({key_sql})')
                column_types = {row[0]: row[1] for row in conn.execute(f'DESCRIBE "{name}"').fetchall()}
                for field, dtype in TYPE_CONTRACT.get(name, {}).items():
                    if column_types.get(field) != dtype:
                        raise TypeError(f"{name}.{field} was {column_types.get(field)}, expected {dtype}")
            for view, source in VIEWS.items():
                conn.execute(f'CREATE VIEW "{view}" AS SELECT * FROM "{source}"')
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    with duckdb.connect(str(temporary), read_only=True) as reopened:
        actual = {name: fingerprint(reopened, name) for name in KEYS}
        if actual != expected:
            raise ValueError("DuckDB readback differs from Spark Parquet")
    temporary.rename(destination)
    return {name: {"rows": value[0], "fingerprint": value[1]} for name, value in actual.items()}
