# EV Charging Gap Analytics

전기차 충전 인프라의 지역별 공급 격차를 비교하는 빅데이터 프로그래밍 과제입니다. 공공데이터 수집기는 원본 응답을 보존하고, 학생이 작성한 Spark·DuckDB 코드가 정제와 분석을 수행합니다. Streamlit은 학생의 조회 모듈이 반환하는 저장 결과를 표시합니다.

## 실행 환경과 데이터

과제 폴더 PowerShell에서 기존 가상환경을 사용하는 명령입니다. 새 환경이 필요한 경우 Python 3.12와 Java 21을 설치하고 먼저 가상환경을 만든 뒤 `requirements.txt`를 설치합니다.

```powershell
. .\scripts\Use-Environment.ps1
python -m pip check
python .\scripts\check_environment.py
python -m streamlit run .\dashboard\app.py
```

기본 JDK 위치가 다르면 환경 스크립트의 `-JavaHome` 인수에 설치 경로를 넘깁니다. 실제 인증키는 로컬 `.env`의 `DATA_GO_KR_API_KEY`에 저장합니다. 배포나 Git에는 빈 `.env.example`을 사용합니다.

| 데이터 | 유지하는 위치와 의미 | 출처 |
| --- | --- | --- |
| 충전소 XML | `data/raw/charger_info/nationwide_20261206`에 전국 충전기 54페이지. 2026-12-06 수집 스냅샷 | [한국환경공단 충전소 정보 API](https://www.data.go.kr/data/15076352/openapi.do) |
| 충전기 상태 XML | `data/raw/charger_status/status_YYYYMMDD_HHMMSS`. 기간과 시도 필터가 있으면 manifest에서 확인 | [한국환경공단 충전기 상태 API](https://www.data.go.kr/data/15076352/openapi.do) |
| 등록대수 CSV | 과제 폴더의 `*_20250407.csv`. 2025-04-07 기준 운행 전기차 대수 | 공공데이터포털 한국교통안전공단 전국 전기차 차종별·용도별 차량 등록대수 |
| 신규등록 XML | `data/raw/vehicle_registration/ev_monthly_202501_202611`. 월별 전국·광역 신규등록 건수 | [한국교통안전공단 신규등록정보 API](https://www.data.go.kr/data/15059401/openapi.do) |
| 지역 대응표 | 로컬 `data/reference/ev_region_code_mapping_20261206.csv` 및 두 기준일 공식 코드표 | [행정표준코드관리시스템](https://www.code.go.kr/) |

기존 정보·신규등록 수집기는 검증된 XML과 요청 이력이 있는 동일 수집 폴더에서 재사용할 수 있습니다.

```powershell
python .\collector\collect_charger_info.py --run 20261206
python .\collector\collect_vehicle_registration.py
python .\collector\collect_charger_status.py --period 5 --zcode 11 --page-limit 2
```

새 충전소 정보 수집에는 `--run`과 함께 검증된 첫 응답의 `--seed-page`, 요청 Unix 시각의 `--seed-time`이 필요합니다. 고정 기간 신규등록 수집을 원본 없이 시작할 때는 `--pilot`과 `--pilot-time`을 지정하고, 서울 2026-11 전기차 응답을 초기 XML로 사용합니다. 상태 수집의 `--run`은 저장 결과 첫 줄의 시간 ID를 사용하며 완료된 동일 실행을 다시 지정하면 XML을 재사용합니다. 상태 API는 최근 갱신분 조회이므로 보존한 표본과 전국 정보 스냅샷은 별개입니다. 미완료 실행의 조회 기간이 지난 경우 새 시간 ID로 시작합니다.

## 학생 구현 경계와 검증

| 학생 파이프라인 단계 | 입력과 결과 명세 | 검증 기준 |
| --- | --- | --- |
| 충전소 읽기·정제 | XML의 `item` 37필드를 UTF-8 문자열로 읽고 파일명과 스냅샷 날짜를 유지. `lat/lng` Double, `output` Decimal(10,3), `year` Integer, 네 일시는 Asia/Seoul의 Timestamp로 파생 | 54페이지 532,442기, 고유 충전소 101,691개, `(statId,chgerId)` 누락·중복 0, 선행 0 유지. 용량 결측 57건과 값·형식 오류를 구분 |
| 등록대수·신규등록 | 등록대수는 MS949 헤더 CSV, 원본 행 식별 기준은 지역명·연료·용도·기준일. 차량 수 다섯 열은 비음수 Long. 신규등록은 UTF-8 XML `response`와 요청 이력에서 월·범위·지역·연료 복원. `dtaCo`는 비음수 Long | 508행에서 차종 소계와 `계`가 행별로 일치. 유효 신규등록 409건은 전국 23건·지역 386건. 전남 `14`의 5개월 미수신은 결측 |
| 지역과 결합 | 원본 지역코드·주소 후보·공통 비교 ID를 구분. 충전기와 차량을 각각 동일 비교 지역 단위로 맞춘 후 비교 ID·비교 수준으로 결합. 전국과 지역, 시도와 시군구를 각기 조회 가능한 수준으로 유지 | 지역 또는 기간 중복키 0, 포함·제외·보류 합계 보존. 결합 전에 각 입력의 비교 키 유일성 확인, 결합 뒤 미매칭 키를 양쪽에서 점검. 분모 결측과 0의 사유 구분 |
| 예외 | 같은 시의 하위 구는 시로 올리고 관할 충돌 후보는 주소·좌표 확인 전 지역 배정 보류. 인천은 두 비교 묶음, 광주·전남은 기존 1:1 매핑. 성주군 두 표기 및 부천시 시 전체 미배정 1대는 최종 정책 적용 | 수준 차이와 관할 충돌 후보를 별도 집계. 성주군 분모 확정 보류, 부천시 1대를 구에 배분하지 않음. 2026-07 이후 신규등록 코드 `5`는 광주·전남 추이에서 보류 |
| 지역 지표 | 학생이 아래 세 지표를 계산해 저장. 분모가 0이거나 비교 지역 등록대수가 미확인이면 해당 지표를 결측으로 제공 | 전국 지표별 건수 = 지역 배정 + 미배정. 동률 규칙을 기록하고 서로 다른 비교 수준의 순위를 비교하지 않음 |

- Q1은 지역의 등록 전기차 수를 설치 충전기 수로 나눈 값을 내림차순으로 비교합니다.
- Q2는 일반 이용 가능 공급량을 설치량으로 나눈 값을 오름차순으로 비교합니다.
- Q3은 등록 전기차 1,000대당 급속 충전기 수를 오름차순으로 비교합니다. 학생이 채택한 급속·완속 분류 근거와 기타·미확인 유형 수를 기록합니다. 커넥터 코드와 출력만으로 분류할 수 없는 값은 근거를 확인할 때까지 보류합니다.
- Q4는 월별 신규등록 흐름을 별도로 표시합니다. 충전기 공급의 월별 이력이 확보되면 같은 비교 경계와 월에서 추이를 비교할 수 있습니다. 한 시점의 공급량과 여러 달의 신규등록으로는 같은 기간의 공급 변화를 측정할 수 없습니다.

## DuckDB 저장·재조회 검증 명세

학생이 작성하는 테이블의 이름은 자유입니다. 날짜는 DATE, 건수는 BIGINT, 코드는 VARCHAR, 비율은 실수 또는 충분한 정밀도의 DECIMAL을 사용합니다.

| 데이터 | 한 행의 의미와 키 | 확인할 조건 |
| --- | --- | --- |
| 정제 충전기 | 스냅샷 날짜 + 충전소 ID + 충전기 ID | 원본 532,442행 추적. 유형, 공급 판정, 지역 품질 상태를 보존 |
| 2025년 전기차 등록대수 | 기준일 + 비교 수준 + 비교 지역 ID. 필요 시 별도 용도 집계 | 비교 지역별 자료와 원본 용도·예외 내역을 추적할 수 있음 |
| 신규등록 | 집계 월 + 범위 + 지역 ID + 연료코드 | 전국 및 지역 구분, 미수신과 관할 미확인 상태 유지 |
| 지역 분석 결과 | 충전소 스냅샷 + 등록대수 기준일 + 비교 수준 + 비교 지역 ID | 같은 범위에서 집계한 분자·분모, 비율, 미확인 지표를 함께 저장 |
| 품질 결과 | 실행 식별자 + 검사명 | 불일치·보류 건수 및 재현 근거 |

적재 후 파일을 닫고 새 연결에서 다시 열어 행 수, 고유 키, 주요 합계와 결측을 비교합니다. 두 번째 실행에서 동일한 입력 스냅샷의 행 수와 합계가 처음 실행과 같아야 합니다. 실패 시 결과의 일부만 남지 않도록 학생 코드에서 트랜잭션 경계를 검토합니다.

## 대시보드 연결

학생이 `database/dashboard_queries.py`에 `load_dashboard_data(db_path)`를 작성합니다. 대시보드는 기본적으로 `database/ev_charging.duckdb`를 사용합니다. 다른 파일은 `EV_ANALYTICS_DB_PATH`로 지정합니다. 함수는 지정한 DuckDB의 저장 결과를 읽어 아래 네 이름의 pandas DataFrame을 딕셔너리로 반환합니다.

| 이름 | 필수 열과 규칙 |
| --- | --- |
| `summary` | 전국 1행. `stock_date`, `charger_snapshot_date`, `registered_evs`, `installed_chargers`, `public_chargers`, `available_chargers` |
| `regions` | `region_id`, `region_name`, `level` (`sido` 또는 `sigungu`), `province_name`, `registered_evs`, `installed_chargers`, `public_chargers`, `available_chargers`, `fast_chargers`, `slow_chargers`, `other_chargers`, `ev_per_charger`, `public_ratio` (0~1), `fast_chargers_per_1000_ev`. 수준과 ID 조합에 한 행 |
| `trend` | `month`, `region_id` (전국은 `national`), `region_name`, `new_registrations`, `status`. 월과 지역 ID 조합에 한 행. 미수신 월의 수치는 결측 |
| `quality` | `check_name`, `count`, `detail` |

저장 결과와 조회 모듈이 준비되면 대시보드는 전국 요약, 지역별 격차, 차량 대비 공급, 급속·완속 현황, 이용 가능 공급량, 신규등록 추이, 지역 상세와 품질을 표시합니다. 지역별 차트에는 비교 범위에서 최대 15개를 표시하고 표에서 해당 범위 전체를 확인할 수 있습니다.

## 제출 문서 작성 체크리스트

1. **1쪽**에 주제 선정 이유, 세 데이터 출처, 수집·원본 보존 방식, 시스템 흐름을 정리합니다.
2. **2쪽**에 Spark 타입·결측·지역 규칙, 결합 키, DuckDB 구조와 재실행 검증 근거를 정리합니다.
3. **3쪽**에 Q1~Q3의 실제 DB 결과 및 해석, 설치·실행 방법, 한계와 AI 사용 범위를 정리합니다. Q4를 포함할 경우 비교 가능한 월별 자료와 적용 범위를 명시합니다.

기존 확인 수치와 학생이 실행한 결과를 구분합니다. 등록대수 기준일 2025-04-07과 충전기 수집일 2026-12-06이 달라 동시점의 공급률로 해석하기 어렵습니다. 즉시 사용 가능 건수는 수집 시점 상태를 나타냅니다.

AI 사용 기록에는 환경·원본·정책 검증, 수집기와 시각화 구현, 인터페이스·테스트·제출 문서 지원을 기록합니다. 학생이 실제 작성한 Spark 정제·결합·분석 및 DuckDB 적재·조회 범위와 실행 근거를 별도로 채웁니다.
