"""Streamlit view of persisted AI reference results."""
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import sys

import pandas as pd
import plotly.express as px
import streamlit as st


REFERENCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REFERENCE))
from database.query import dashboard_data


def project_dashboard():
    path = REFERENCE.parent / "dashboard" / "app.py"
    spec = spec_from_file_location("existing_ev_dashboard", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def db_path():
    if explicit := os.environ.get("EV_REFERENCE_DB_PATH"):
        file = Path(explicit).expanduser()
        return file if file.is_file() else None
    ready = sorted((REFERENCE / "data/runs").glob("*/SUCCESS"), key=lambda item: item.stat().st_mtime, reverse=True)
    return ready[0].with_name("ev_charging.duckdb") if ready else None


def count_text(value):
    return "미확인" if pd.isna(value) else f"{value:,.0f}"


def selectable_comparisons(frame, key):
    name = st.selectbox("비교 수준", ["시군구·비교 묶음", "시도"], key=key)
    return frame.loc[frame["level"].eq("sigungu" if name.startswith("시군구") else "sido")]


def bars(frame, value, label, count=15):
    plotted = frame.loc[frame[value].notna()].head(count)
    if plotted.empty:
        st.info("현재 비교 범위에 계산된 결과가 없습니다.")
        return
    chart = px.bar(plotted, y="region_name", x=value, orientation="h", color_discrete_sequence=["#087C75"],
                   labels={"region_name": "지역", value: label})
    chart.update_yaxes(autorange="reversed")
    if value.endswith("_ratio"):
        chart.update_xaxes(tickformat=".0%")
    st.plotly_chart(chart, width="stretch")


def overview(frames, existing):
    row = frames["summary"].iloc[0]
    existing.show_summary(row)
    left, right = st.columns(2)
    left.metric("API 수집 기준 충전소", count_text(row["station_count"]))
    right.metric("확정 지역 등록대수 소계", count_text(row["verified_stock_subtotal"]))
    st.caption("전국 등록 전기차는 CSV 원본 합계입니다. 성주군 두 표기와 부천시 미배정분이 원본 합계에 포함됩니다.")
    st.caption("지역별 충전기 수에는 주소·관할을 확인한 행이 포함됩니다. 즉시 사용 가능은 수집 시점 기준입니다.")


def accessibility(frames):
    st.header("일반 이용 가능 공급")
    frame = selectable_comparisons(frames["regions"], "access-level")
    ordered = frame.sort_values(["access_rank", "region_name"])
    bars(ordered, "public_ratio", "일반 이용 가능 공급량 / 설치량")
    st.dataframe(ordered[["region_name", "installed_chargers", "restricted_chargers", "restricted_ratio",
                          "public_chargers", "available_chargers", "instant_ratio"]].rename(columns={
        "region_name": "지역", "installed_chargers": "설치", "restricted_chargers": "이용자 제한",
        "restricted_ratio": "이용자 제한 비율", "public_chargers": "일반 이용 가능",
        "available_chargers": "수집 시 즉시 사용", "instant_ratio": "즉시 사용 / 일반 이용 가능",
    }), hide_index=True, width="stretch")
    st.subheader("전국 설치 충전기의 상태")
    codes = {"0": "알 수 없음", "1": "통신 이상", "2": "사용 가능", "3": "충전 중",
             "4": "운영 중지", "5": "점검 중", "9": "상태미확인"}
    values = frames["status"].assign(상태=frames["status"]["stat"].map(codes).fillna("기타"))
    st.plotly_chart(px.bar(values, x="상태", y="charger_count", labels={"charger_count": "충전기 수"},
                           color_discrete_sequence=["#2563A5"]), width="stretch")


def fast_charging(frames):
    st.header("급속·완속 충전기")
    frame = selectable_comparisons(frames["regions"], "fast-level")
    ordered = frame.sort_values(["fast_rank", "region_name"])
    bars(ordered, "fast_chargers_per_1000_ev", "등록 전기차 1,000대당 확인된 급속 충전기")
    st.dataframe(ordered[["region_name", "fast_chargers", "slow_chargers", "other_chargers",
                          "fast_ratio", "ev_per_fast_charger"]].rename(columns={
        "region_name": "지역", "fast_chargers": "급속", "slow_chargers": "완속", "other_chargers": "미확인",
        "fast_ratio": "급속 / 설치", "ev_per_fast_charger": "급속 1기당 등록 전기차",
    }), hide_index=True, width="stretch")
    st.caption("유형 코드로 속도를 확인할 수 없는 충전기는 미확인으로 표시합니다. 비율의 분모에는 전체 설치량을 사용합니다.")


def main():
    st.set_page_config(page_title="전기차 충전 인프라 · 학습 참고", layout="wide")
    st.title("전기차 충전 인프라")
    st.caption("AI 학습·검증용 참고 구현")
    path = db_path()
    if path is None:
        st.info("완료된 참고 실행의 DuckDB 결과가 필요합니다.")
        return
    try:
        frames = dashboard_data(path)
    except Exception as error:
        st.error(f"DuckDB 결과를 읽을 수 없습니다. 오류 종류 {type(error).__name__}")
        return
    if len(frames["summary"]) != 1:
        st.info("전국 요약 결과가 확인되면 화면에 표시됩니다.")
        return

    existing = project_dashboard()
    tabs = st.tabs(["전국 요약", "지역 비교", "이용 제한", "급속 충전", "신규등록", "데이터 품질"])
    with tabs[0]:
        overview(frames, existing)
    with tabs[1]:
        existing.show_comparison(frames["regions"])
    with tabs[2]:
        accessibility(frames)
    with tabs[3]:
        fast_charging(frames)
    with tabs[4]:
        existing.show_trend(frames["trend"])
        st.caption("월별 신규등록은 광역 단위의 흐름입니다. 충전기 공급 스냅샷의 월별 변화를 측정한 자료는 없습니다.")
    with tabs[5]:
        st.header("데이터 품질과 한계")
        quality = frames["quality"].rename(columns={"check_name": "검사", "count": "건수", "detail": "기준"})
        st.dataframe(quality, hide_index=True, width="stretch")
        st.caption("관할 충돌 후보는 배정 전까지 보류합니다. 2025년 차량 등록대수와 2026년 충전기 공급량은 기준일이 다릅니다.")


if __name__ == "__main__":
    main()
