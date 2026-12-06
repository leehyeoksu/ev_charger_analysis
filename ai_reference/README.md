# EV Charging Gap Analytics — AI 학습·검증용 참고 구현

이 디렉터리는 별도 AI 참고 구현이다. 기존 과제의 학생 작성 파일과 원본은 부모 디렉터리에 둔다. 제출용 설명에는 참고 코드와 학생이 직접 작성한 코드를 구분한다.

오프라인 재실행 비교와 분석 결과는 [최종 검증 보고서](FINAL_VERIFICATION.md)에 정리했다.

## 실행

과제 폴더를 PowerShell로 열고 이미 설치한 환경을 사용한다.

```powershell
. .\scripts\Use-Environment.ps1
python .\ai_reference\run_all.py --run-id local_a
python .\ai_reference\run_all.py --run-id local_b
python .\ai_reference\tests\verify_completed_runs.py .\ai_reference\data\runs\local_a --compare .\ai_reference\data\runs\local_b
python -m streamlit run .\ai_reference\dashboard\app.py
```

기본 실행은 API를 호출하지 않는다. 같은 실행 이름의 결과를 보존하므로 다시 계산할 때는 새 이름을 사용한다. 시작과 종료 때 보존 원본의 SHA-256을 비교한다. 실행 결과는 `data/runs/<실행명>/`에 저장된다. `SUCCESS`가 생성된 실행만 대시보드에서 선택한다. 특정 DB를 보려면 `EV_REFERENCE_DB_PATH`에 해당 `ev_charging.duckdb` 경로를 지정한다.

기존 수집기를 직접 호출할 수도 있다. 명시적 수집 옵션은 기존 수집 코드로 전달되며 별도 원본 실행을 만든다. 새로 수집한 데이터가 검증된 2026년 12월 6일 스냅샷을 대체하지 않는다.

```powershell
python .\ai_reference\run_all.py --collector status -- --period 5 --zcode 11
```

정보와 신규등록 수집에는 각각 `--collector info`와 `--collector registration`을 사용한다. 새 수집에 필요한 검증된 초기 XML 인수는 기존 실행 가이드와 각 수집기의 `--help`를 참조한다. 키는 기존 로컬 `.env`에서만 관리한다.

## 시스템 구조

1. `pipeline/input_snapshot.py`가 보존 원본, 계획·요청 이력, 지역 대조 자료를 확인한다.
2. `pipeline/clean_*.py`가 Spark에서 충전기·누적 등록대수·월별 신규등록을 정제한다.
3. `pipeline/region_mapping.py`가 공통 지역 ID를 부여하고, `build_region_comparison.py`가 비교 수준별 집계에 전체 외부 조인을 적용한다.
4. `pipeline/analysis.py`가 Spark에서 분모가 유효한 지표와 순위를 계산한다.
5. `database/load.py`가 정제본·분석 결과를 DuckDB에 트랜잭션으로 적재하고 닫은 뒤 다시 열어 Parquet과 일치하는지 확인한다.
6. `dashboard/app.py`는 기존 대시보드의 요약·지역 비교·신규등록 화면을 재사용해 DuckDB 결과를 Plotly로 표시한다.

Windows에 Hadoop `winutils.exe`가 없는 환경에서는 Spark 기본 Parquet 쓰기가 실패한다. 이 구현의 정제·결합·집계·분석은 Spark에서 진행한다. 로컬 전용 Parquet 저장에 Arrow를 사용하며, 실행자 메모리에 들어오는 규모를 전제로 한다.

## 분석·품질 기준

- 충전기 ID와 코드를 문자열로 보존한다. 결측, 형식 오류, 범위 위반은 원본에서 분리한다. 일시는 한국 시각을 적용한다.
- 충전소의 관할 충돌 후보와 해석되지 않은 주소는 미배정으로 남긴다. 시와 비자치구는 공통 상위 시로 비교한다. 인천 개편은 검증된 두 묶음, 광주·전남은 공식 1:1 대응을 적용한다. 광역 단계에서 옛 광주와 전남은 현행 통합 관할의 범위로 집계한다.
- 성주군 두 표기가 존재하는 지역과 부천시 미배정 행이 포함된 범위의 확정 등록대수·차량 대비 비율을 비워 둔다. 전국 화면에는 출처가 표시된 CSV 원본 합계와 검증 가능 행의 소계를 함께 표시한다.
- 급속 코드는 01·03·04·05·06·10, 완속은 02·08로 사용한다. 03·06·10은 급속 DC 방식이 포함된 장비다. AC3상만 있는 07, NACS 단독 09, 그 외 분류할 근거가 부족한 값은 미확인으로 보존한다. `powerType`은 사용하지 않는다. 이 기준은 충전기 유형 코드에 근거한 분류이며 충전 세션의 실제 전력이나 대기시간을 측정하지 않는다. [한국환경공단 OpenAPI 활용가이드](https://www.data.go.kr/data/15076352/openapi.do), [무공해차 충전시설 공모의 급속 혼합형 분류](https://ev.or.kr/nportal/file/downloadJfile.do?FILE_MASK=20240306153FB95BF624604E99831F4B5B157A70B9#page=24)
- Q1의 설치 및 일반 이용 가능 충전기당 등록 전기차 수, Q2의 일반 이용 가능 비율과 즉시 사용 가능 비율, Q3의 급속 충전기 지표를 저장한다. 공급표의 순위는 이용자가 몰리는 시간이나 실제 혼잡을 뜻하지 않는다.
- 신규등록은 월별·광역의 별도 지표다. 전남 코드 14의 5개월 미수신과 2026-07 이후 광주 코드 05의 관할 미확인 관측을 구별한다. 코드 05의 보고 수치는 보존하고 지역 추이에서는 비워 둔다.
- 등록대수 기준일은 2025-04-07, 충전기 공급량의 수집일은 2026-12-06이다. Q1은 등록대수를 해당 지역에 배정된 설치 충전기 수로 나눈다. 지역을 확정하지 못한 충전기는 전국 공급량과 미배정 내역에 포함한다.

## 제출용 문서를 직접 작성할 때

1. 1쪽에 주제 선정 이유, 공식 데이터 출처, 시스템 흐름과 서로 다른 기준일을 정리한다.
2. 2쪽에 Spark 지역 판정과 조인, DuckDB 테이블 키, 누락·보류 정책을 설명한다.
3. 3쪽에 실제 Q1~Q3 결과, 한계, 실행 방법과 AI 사용 내역을 기록한다. 이 참고 디렉터리의 코드는 AI 작성으로 표기한다.
