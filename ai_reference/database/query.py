"""Read stored values for the dashboard without recomputing metrics."""
import duckdb


def dashboard_data(path):
    with duckdb.connect(str(path), read_only=True) as conn:
        return {
            "summary": conn.execute("SELECT * FROM overview_summary").fetchdf(),
            "regions": conn.execute("SELECT * FROM regional_analysis").fetchdf(),
            "trend": conn.execute("SELECT * FROM monthly_registration_analysis ORDER BY month, region_id").fetchdf(),
            "quality": conn.execute("SELECT * FROM data_quality_summary ORDER BY check_name").fetchdf(),
            "status": conn.execute("SELECT * FROM charger_status_distribution ORDER BY stat").fetchdf(),
        }


def rankings(path):
    with duckdb.connect(str(path), read_only=True) as conn:
        rankings = {}
        for field, name in (("supply_rank", "Q1"), ("access_rank", "Q2"), ("fast_rank", "Q3")):
            cursor = conn.execute(
                f"""SELECT region_name, registered_evs, installed_chargers, ev_per_charger, ev_per_public_charger,
                           public_ratio, restricted_chargers, public_chargers, available_chargers,
                           fast_chargers, slow_chargers, other_chargers, fast_ratio, fast_chargers_per_1000_ev, "{field}"
                    FROM regional_analysis WHERE level = 'sigungu' AND "{field}" IS NOT NULL
                    ORDER BY "{field}", region_id LIMIT 5"""
            )
            columns = [item[0] for item in cursor.description]
            rankings[name] = [dict(zip(columns, row)) for row in cursor.fetchall()]
    return rankings
