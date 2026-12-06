"""Display EV charging analysis supplied by the student's database adapter."""

from importlib import import_module
import os
from pathlib import Path
import sys

import pandas as pd
import plotly.express as px
import streamlit as st


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = PROJECT_ROOT / "database" / "ev_charging.duckdb"
ADAPTER = "database.dashboard_queries"
METRICS = {
    "ev_per_charger": "설치 충전기 1기당 등록 전기차",
    "public_ratio": "일반 이용 가능 충전기 비율",
    "fast_chargers_per_1000_ev": "등록 전기차 1,000대당 급속 충전기",
}
REGION_COLUMNS = {
    "region_id", "region_name", "level", "province_name",
    "registered_evs", "installed_chargers", "public_chargers", "available_chargers",
    "fast_chargers", "slow_chargers", "other_chargers", *METRICS,
}
COUNT_LABELS = {
    "registered_evs": "등록 전기차",
    "installed_chargers": "설치 충전기",
    "public_chargers": "일반 이용 가능",
    "available_chargers": "수집 시 즉시 사용 가능",
    "fast_chargers": "급속",
    "slow_chargers": "완속",
    "other_chargers": "기타·미확인",
}


def number(value, unit):
    return "미확인" if pd.isna(value) else f"{value:,.0f}{unit}"


def get_frames():
    db_path = Path(os.environ.get("EV_ANALYTICS_DB_PATH", str(DEFAULT_DB))).expanduser()
    if not db_path.is_absolute():
        db_path = PROJECT_ROOT / db_path
    if not db_path.is_file():
        st.info("DuckDB 결과 파일을 찾을 수 없습니다. 학생이 작성한 파이프라인에서 저장한 결과를 연결하면 지표가 표시됩니다.")
        return None
    if str(PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(PROJECT_ROOT))
    try:
        adapter = import_module(ADAPTER)
        frames = adapter.load_dashboard_data(db_path)
    except ModuleNotFoundError as error:
        if error.name in {"database", ADAPTER}:
            st.info("학생이 작성한 DB 조회 모듈을 연결하면 저장된 분석 결과가 표시됩니다.")
        else:
            st.error(f"DB 조회 모듈을 불러오지 못했습니다. 오류 종류 {type(error).__name__}")
        return None
    except Exception as error:
        st.error(f"DB 결과를 읽지 못했습니다. 오류 종류 {type(error).__name__}")
        return None
    required = {
        "summary": {"stock_date", "charger_snapshot_date", "registered_evs", "installed_chargers",
                    "public_chargers", "available_chargers"},
        "regions": REGION_COLUMNS,
        "trend": {"month", "region_id", "region_name", "new_registrations", "status"},
        "quality": {"check_name", "count", "detail"},
    }
    for name, columns in required.items():
        frame = frames.get(name) if isinstance(frames, dict) else None
        if not isinstance(frame, pd.DataFrame) or not columns.issubset(frame.columns):
            st.error(f"DB 조회 결과의 {name} 표가 연결 명세와 일치하지 않습니다.")
            return None
    if len(frames["summary"]) != 1:
        st.info("조회 결과에 유일한 전국 요약 행이 확인되면 화면을 표시합니다.")
        return None
    return frames


def show_summary(summary):
    st.header("전국 요약")
    st.caption(f"등록대수 기준일 {summary['stock_date']} · 충전소 수집일 {summary['charger_snapshot_date']}")
    for column, (field, unit) in zip(st.columns(4), (
        ("registered_evs", "대"), ("installed_chargers", "기"),
        ("public_chargers", "기"), ("available_chargers", "기"),
    )):
        column.metric(COUNT_LABELS[field], number(summary[field], unit))


def show_comparison(regions):
    st.header("지역별 공급 격차")
    if regions.empty:
        st.info("조회된 지역별 분석 결과가 없습니다.")
        return
    level_name = st.radio("비교 단위", ["시도", "시군구·비교 묶음"], horizontal=True)
    level = {"시도": "sido", "시군구·비교 묶음": "sigungu"}[level_name]
    scope = regions.loc[regions["level"].eq(level)]
    provinces = sorted(scope["province_name"].dropna().unique())
    province = st.selectbox("시도 필터", ["전체", *provinces])
    if province != "전체":
        scope = scope.loc[scope["province_name"].eq(province)]
    if scope.empty:
        st.info("이 비교 범위의 조회 결과가 없습니다.")
        return
    metric = st.selectbox("비교 지표", list(METRICS), format_func=METRICS.get)
    lowest_first = metric != "ev_per_charger"
    ranked = scope.loc[scope[metric].notna()].sort_values([metric, "region_name"], ascending=[lowest_first, True])
    if ranked.empty:
        st.info("현재 범위에서 계산된 지표가 없습니다.")
    else:
        top = ranked.head(15)
        chart = px.bar(top, x=metric, y="region_name", orientation="h", color_discrete_sequence=["#196B89"],
                       labels={metric: METRICS[metric], "region_name": "지역"})
        chart.update_yaxes(autorange="reversed")
        if metric == "public_ratio":
            chart.update_xaxes(tickformat=".0%")
        st.plotly_chart(chart, width="stretch")
    columns = ["region_name", "registered_evs", "installed_chargers", "public_chargers",
               "ev_per_charger", "public_ratio", "fast_chargers_per_1000_ev"]
    st.dataframe(scope[columns].rename(columns={"region_name": "지역", **COUNT_LABELS, **METRICS}),
                 hide_index=True, width="stretch")

    labels = scope.drop_duplicates("region_id").set_index("region_id")["region_name"].to_dict()
    region = st.selectbox("상세 지역", list(labels), format_func=labels.get)
    row = scope.loc[scope["region_id"].eq(region)].iloc[0]
    left, right = st.columns(2)
    display_counts(left, row, "급속·완속 충전기", ["fast_chargers", "slow_chargers", "other_chargers"])
    display_counts(right, row, "이용 가능 공급량", ["public_chargers", "available_chargers"])


def display_counts(container, row, title, fields):
    container.subheader(title)
    points = pd.DataFrame({"구분": [COUNT_LABELS[field] for field in fields], "충전기 수": [row[field] for field in fields]})
    if points["충전기 수"].isna().all():
        container.info("조회된 수치가 없습니다.")
        return
    chart = px.bar(points, x="구분", y="충전기 수", color_discrete_sequence=["#207E72"])
    container.plotly_chart(chart, width="stretch")


def show_trend(trend):
    st.header("월별 전기차 신규등록")
    if trend.empty:
        st.info("조회된 신규등록 집계가 없습니다.")
        return
    labels = trend.drop_duplicates("region_id").set_index("region_id")["region_name"].to_dict()
    regions = sorted(labels, key=lambda value: (value != "national", labels[value]))
    selected = st.selectbox("신규등록 집계 범위", regions, format_func=labels.get)
    subset = trend.loc[trend["region_id"].eq(selected)].sort_values("month")
    if subset["new_registrations"].notna().any():
        chart = px.line(subset, x="month", y="new_registrations", markers=True, hover_data=["status"],
                        color_discrete_sequence=["#196B89"], labels={"month": "집계 월", "new_registrations": "신규등록 대수"})
        chart.update_traces(connectgaps=False)
        st.plotly_chart(chart, width="stretch")
    else:
        st.info("이 범위의 월별 신규등록 수치가 확인되지 않았습니다.")
    st.dataframe(subset[["month", "new_registrations", "status"]].rename(
        columns={"month": "집계 월", "new_registrations": "신규등록 대수", "status": "자료 상태"}),
        hide_index=True, width="stretch")


def main():
    st.set_page_config(page_title="전기차 충전 인프라", layout="wide")
    st.title("전기차 충전 인프라")
    frames = get_frames()
    if frames is None:
        return
    show_summary(frames["summary"].iloc[0])
    show_comparison(frames["regions"])
    show_trend(frames["trend"])
    st.header("데이터 품질")
    if frames["quality"].empty:
        st.info("조회된 품질 검증 항목이 없습니다.")
    else:
        st.dataframe(frames["quality"][["check_name", "count", "detail"]].rename(
            columns={"check_name": "검사", "count": "건수", "detail": "근거"}),
            hide_index=True, width="stretch")


if __name__ == "__main__":
    main()
