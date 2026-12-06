# 전기차 충전 인프라 공급 격차 분석 · 최종 검증 보고서

2026년 12월 6일 | AI 학습·검증용 참고 구현

**재개한 오프라인 실행 `verified_b_resumed`와 충전용량 검사를 수정한 최종 실행 `verified_b_final`은 모두 `verified_a`와 같은 결과를 냈다.** 각각 DuckDB 테이블 10개의 총 534,456행을 고유키로 짝지어 모든 컬럼 값을 비교했다. 값이 다르거나 한쪽에만 있는 행은 두 대조 모두 0건이었다. 중단된 `verified_b`는 별도로 보존했다. [첫 실행 기록](data/runs/verified_a/validation.json) · [중단 후 재실행](data/runs/verified_b_resumed/validation.json) · [수정 후 최종 실행](data/runs/verified_b_final/validation.json)

## 1. 분석 질문과 결과

충전기가 많이 설치된 지역도 이용자 제한이나 급속 충전기 부족 때문에 일반 운전자가 쓸 수 있는 공급은 적을 수 있다. 이 프로젝트는 등록 차량 수, 설치 수, 일반 이용 가능 여부, 충전기 유형을 각각 비교한다. 차량 등록대수는 **2025-04-07**, 충전기 공급은 **2026-12-06** 기준이다. 순위에는 지역이 확인된 충전기만 들어간다.

| 질문 | 시군구·비교 묶음에서 확인한 결과 | 산출 근거 |
|---|---|---|
| Q1. 설치 충전기 1기당 등록 전기차가 가장 많은 곳은? | 전남 신안군 **45.14대**. 울릉군 17.69대, 부산 중구 17.54대 순 | 신안군 등록 7,628대 ÷ 설치 169기. 일반 이용 가능 79기만 적용하면 1기당 96.56대. 등록대수를 확정한 226곳 비교 |
| Q2. 설치 대비 일반 이용 가능 비율이 가장 낮은 곳은? | 부산 북구 **14.74%**. 부산 수영구 17.85%, 부산 연제구 18.48% 순 | 북구 설치 2,605기 중 일반 이용 가능 384기, 이용 제한 2,221기. 일반 이용 가능 중 수집 당시 즉시 사용 가능 294기. 228곳 비교 |
| Q3. 등록 전기차 1,000대당 확인된 급속 충전기가 가장 적은 곳은? | 전남 신안군 **6.29기**. 부산 동구 8.88기, 인천 계양구 11.09기 순 | 신안군 급속 48기, 완속 119기, 유형 미확인 2기. 급속 1기당 158.92대. 226곳 비교 |
| Q4. 신규등록 흐름은 어떻게 바뀌었나? | 전국 2026년 10월 35,260대 → 11월 31,946대, 전월 대비 **9.40% 감소** | 전국 월별 응답을 사용했다. 충전기 공급 관측 시점이 하나여서 같은 기간 공급의 증감이나 상관관계는 판단을 보류했다. |

공급 지표는 비교 후보를 찾는 용도다. 운행 지역, 충전 수요, 실제 출력, 방문자 수, 대기시간은 관측하지 않았다. 차량과 충전기의 기준일 차이, 그리고 지역 미배정 충전기의 분포에 따라 순위가 달라질 수 있다.

## 2. 데이터 출처와 실행 구조

| 자료 | 이번 실행에서 읽은 내용 | 역할 |
|---|---|---|
| 한국환경공단 전기자동차 충전소 정보 | 보존한 `getChargerInfo` XML 54페이지, 항목 532,442개. 수집 완료 시각 2026-12-06 19:59:19 KST | 충전기 1기당 한 행. 해당 응답에 포함된 상태로 즉시 사용 가능 수를 계산 |
| 한국교통안전공단 전국 전기차 차종별·용도별 등록대수 | 2025-04-07 운행차량 기준 CSV, MS949, 508행 × 8열, 지역명 254개 | 사업용·비사업용별 운행 차량 수. 차종별 합계와 `계` 대조. [보존 CSV](<../한국교통안전공단_전국_전기차_차종별_용도별_차량_등록대수(운행차량기준)_20250407.csv>) |
| 한국교통안전공단 자동차 신규등록 통계 | 전기 연료 코드 `useFuelCode=5`. 2025-01~2026-11 월별 정상 XML 409개 | 응답 `dtaCo`를 월별 신규등록 건수로 사용. 전국 응답 23개와 광역 지역 응답 386개를 구분 |
| 행정구역 기준 | 법정동 코드, CSV 지역명 검토 자료, 개편 전후 비교 지역 매핑 | 원본 지역명·코드에서 동일 경계의 비교 지역 ID를 결정 |

입력은 기존 수집기가 저장한 파일을 재사용했다. 재개한 실행과 수정 후 실행의 신규 API 호출은 **0회**다. 원본 464개와 수집 계획·요청 이력 4개, 지역 기준 자료 3개를 합친 **471개** 파일의 SHA-256이 세 실행에서 같았고 각 실행의 시작과 종료 사이에도 같았다. [충전소 공식 API](https://www.data.go.kr/data/15076352/openapi.do) · [신규등록 공식 API](https://www.data.go.kr/data/15059401/openapi.do) · [행정표준코드](https://www.code.go.kr/stdcode/regCodeL.do) · [수집 이력과 원본 해시](data/runs/verified_b_final/source_hashes.json)

보존 XML·CSV → Spark 스키마 적용과 정제 → 공통 지역별 집계 및 전체 외부 조인 → Spark 지표·순위 → Parquet 9개 → DuckDB 트랜잭션 적재와 재조회 → Streamlit·Plotly. Windows에서는 Spark가 계산한 결과를 Arrow로 전달해 Parquet을 저장했다. 이 경로는 결과 테이블 하나가 드라이버 메모리에 들어가는 규모에서 검증했다.

## 3. 정제와 지역 결합

- **충전기** 원본 37개 필드와 문자열 ID·지역코드를 보존했다. `(statId, chgerId)` 중복은 0건이며 `ME174013 / 01`이 원래 문자열로 조회됐다. 좌표는 실수, 용량은 Decimal(10,3), 설치연도는 정수, 일시는 한국 시각으로 변환했다. 원본 결측, 변환 실패, 유효 범위 위반을 별도 상태로 기록했다.
- **공급량** 설치 528,488기는 삭제 표시가 N인 행이다. 이 중 이용 제한이 N인 188,283기가 일반 이용 가능, 그중 수집 시 상태가 2인 145,285기가 즉시 사용 가능이다. 삭제 표시 Y는 3,954기다. 상태 9인 20,786기 중 일반 이용 가능 조건에 든 10,440기는 즉시 사용 가능 집계에서 제외했다. 세 공급 지표는 포함 관계다.
- **급속·완속** 설치 기준 급속 52,589기, 완속 469,803기, 미확인 6,096기의 합이 528,488기다. 유형 코드 01·03·04·05·06·10을 급속, 02·08을 완속으로 분류했다. AC3상 단독·NACS 단독 등 속도를 확정할 수 없는 유형은 미확인으로 남겼다. `powerType`은 532,442행 모두 공란이다. [충전소 정보 활용가이드](https://www.data.go.kr/data/15076352/openapi.do) · [충전시설 급속 혼합형 분류 근거](https://ev.or.kr/nportal/file/downloadJfile.do?FILE_MASK=20240306153FB95BF624604E99831F4B5B157A70B9#page=24)
- **지역** 코드·주소 일치 402,572건, 동일 시의 시·구 수준 차이 97,981건에 공통 지역을 배정했다. 관할 충돌 후보 432건과 판정 불가 31,457건은 보류했다. 보류한 31,889행 중 설치 31,888기, 일반 이용 가능 4,127기, 즉시 사용 가능 3,101기는 전국 지표에 포함된다. 주소 결측은 판정 불가 중 1건이다.
- **개편 경계** 옛 인천 중구·동구 ↔ 제물포구·영종구, 옛 서구 ↔ 서해구·검단구를 각각 하나로 묶었다. 광주·전남의 시군구에는 확인된 1:1 대응을 적용하고 광역 비교에는 공통 통합 경계를 사용했다. 비자치구는 부모 시 단위에서 비교했다. [기존 지역 매핑표](../data/reference/ev_region_code_mapping_20261206.csv) · [표본 검증 기록](../data/reference/charger_region_api_validation.md)
- **등록대수와 조인** 전국 CSV 원본 합계는 719,039대, 보류 6행을 제외한 소계는 717,666대다. 성주군 두 표기 1,345대·27대는 중복 여부 확인 전까지 보류했다. 부천시 미배정 1대는 구에 배분하지 않았다. 보류분을 포함하는 비교 지역의 확정 등록대수와 관련 비율은 NULL이다. 차량·충전기를 각각 `(level, region_id)`당 1행으로 만든 뒤 전체 외부 조인했다. 매칭은 시도 16곳, 시군구·비교 묶음 228곳이다. 각 수준에서 중복 키와 한쪽에만 있는 지역은 모두 0건이다. 배정된 공급의 합에 미배정분을 더하면 전국 공급과 일치했다.
- **신규등록** 23개월 × (전국 1 + 지역 17) = 414칸이다. 전남 지역 코드 14의 2026년 7~11월 미수신 5칸은 NULL이다. 같은 기간 지역 코드 05의 5칸은 응답 수를 보존하고 개편 후 관할이 확정되지 않아 지역 추이에서 제외했다. 차량 연료 코드 5와 지역 코드 05는 별개다. 전국 수치에 시도 수치를 다시 더하지 않았다.

## 4. 품질·저장·화면 검증

| 검사 | 판정 | 실제 확인 결과 |
|---|---|---|
| 개발환경과 Spark 실행 | PASS | Windows, Python 3.12.10, Java 21.0.12, PySpark 4.3.0, DuckDB 2.0.1, Streamlit 1.68.0, Plotly 7.2.0, PyArrow 26.0.1. Spark를 local[4], Asia/Seoul로 실행 |
| 원본과 고유키 보존 | PASS | 54페이지 연속, 충전기 532,442행·고유키 532,442개·고유 충전소 101,691개. XML의 37개 필드를 DB 원본 컬럼과 키별로 직접 대조했다. 텍스트가 없는 XML 태그를 빈 문자열로 읽는 표현 차이 외 값 차이 0건. CSV 508행 보존, 차종 합계 불일치 0건 |
| 숫자·일시 품질 | PASS | 원본 8개 변환 필드 모두 형식 변환 실패 0건. 충전용량 결측 57건, 설치연도 1900 보류 2건. 일시 결측은 `statUpdDt` 2,623건, `lastTsdt` 18,002건, `lastTedt` 16,204건, `nowTsdt` 407,683건 |
| 일시 이상 후보 | 기록 | 마지막 충전 종료 일시 88,604건에 품질 표시. 시작보다 이른 종료 88,592건과 수집 후 종료 12건이다. 개별 세션 대응이 확인되지 않아 장애 건수로 해석할 수 없다 |
| Spark 정제·결합·분석 | PASS | 공급 지표 3개 재현, 원본 대비 지역·차량 합계 보존. Q1·Q2·Q3 실제 순위와 Q4 전국 월별 추이 재조회 |
| DuckDB·재실행 일관성 | PASS | 성공한 세 실행의 품질 지표 70개·순위·입력 파일 해시 일치. 9개 데이터 테이블 각각의 행 수와 행 해시 집계가 Spark Parquet과 일치. 메타데이터 포함 10개 영구 테이블의 모든 행·컬럼 값 및 스키마와 뷰 4개 정의도 직접 대조 |
| 화면 표시 | PASS | 세 DB를 각각 연결해 Streamlit 탭 6개를 확인했다. 기준 DB에서 Plotly 차트 7개와 주요 수치, 지역·비교 수준 필터 동작, 루프백 서버 상태 응답 HTTP 200을 확인했다. DB 미생성 시 안내 1개, 차트 0개 |
| 자동 테스트 | PASS | 수정 후 Spark 회귀 테스트 3개와 기존 수집기·화면 인터페이스 테스트 3개 통과. 별도 입력 23건으로 자료형·미정 공급 판정을 확인했다. 수집기 재시도와 저장 파일 재사용에는 모의 응답 사용 |
| Git·보안 | PASS | 로컬 참고 브랜치에서 추적 이력과 준비한 파일을 검사했다. 실제 키·자격증명 패턴 탐지 0건. 인증파일·원본·DB·가상환경을 제외했다. 공개 저장소로 보낸 파일은 0개 |

추가 표본 검증에서 충전용량 `-1e2`와 `7.1234e0`가 각각 음수·소수 자릿수 검사를 통과하는 사례를 발견했다. 참고 구현은 충전용량에 일반 십진 표기만 허용하도록 수정했다. 두 입력 모두 원문은 유지하고 상태는 `PARSE_ERROR`, 변환값은 NULL로 처리한다. 이번 원본의 충전용량에서 지수 표기는 0건이다.

### 기준 실행과 두 재실행의 DuckDB 직접 비교

테이블별 고유키로 전체 외부 조인한 뒤 NULL을 포함해 모든 필드 값을 대조했다. 컬럼 타입·키 제약·인덱스·뷰 정의도 비교했다. 별도의 시험용 DB에서 NULL 값 변경, 키 교체에 따른 추가·누락, 뷰 정의 변경을 각각 검출했다. 표의 행 수는 DB 하나당 수치다. 534,456은 검증용 여러 테이블의 행 수 합이다.

| 테이블 | 행 수 | 변경·누락 행 |
|---|---:|---:|
| `chargers_clean` | 532,442 | 0 |
| `vehicle_stock_clean` | 508 | 0 |
| `new_registrations_clean` | 414 | 0 |
| `region_mapping` | 523 | 0 |
| `region_comparison` | 244 | 0 |
| `regional_analysis` | 244 | 0 |
| `data_quality_summary` | 70 | 0 |
| `overview_summary` | 1 | 0 |
| `charger_status_distribution` | 6 | 0 |
| `run_metadata` | 4 | 0 |
| **합계** | **534,456** | **0** |

정제 테이블의 고유키는 각각 스냅샷 일자·충전소 ID·충전기 ID, 등록 기준일·원본 지역명·연료·용도, 월·지역·연료다. 급속·이용 접근성·공급 뷰는 같은 지역 분석 테이블의 결과를, 월별 뷰는 신규등록 테이블의 결과를 제공한다. 데이터 타입 확인과 고유 인덱스 생성 후 트랜잭션을 완료하고, DB를 닫았다 다시 열어 검증했다. [스키마와 적재 검증](database/load.py) · [최종 DB](data/runs/verified_b_final/ev_charging.duckdb)

## 5. 다시 실행하는 방법

기존 과제 폴더에서 PowerShell을 연다. 이 PC에서는 준비된 가상환경과 보존 자료를 그대로 사용한다. 새 환경에는 Python 3.12와 JDK 21, 부모 프로젝트의 `requirements.txt` 패키지, 보존 원본과 매핑 자료가 필요하다. 설치 명령은 `py -3.12 -m venv .venv`와 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`다. Git에 포함하지 않은 원본·참조 자료의 상대 경로와 해시는 실행 증빙에 있다. [입력 목록](data/runs/verified_b_resumed/source_hashes.json)

```powershell
. .\scripts\Use-Environment.ps1
python .\ai_reference\tests\verify_completed_runs.py .\ai_reference\data\runs\verified_a --compare .\ai_reference\data\runs\verified_b_resumed
python .\ai_reference\tests\verify_completed_runs.py .\ai_reference\data\runs\verified_a --compare .\ai_reference\data\runs\verified_b_final
$env:EV_REFERENCE_DB_PATH = (Resolve-Path .\ai_reference\data\runs\verified_b_final\ev_charging.duckdb).Path
python -m streamlit run .\ai_reference\dashboard\app.py
```

전체 계산을 다시 하려면 같은 환경에서 `python .\ai_reference\run_all.py --run-id local_check_01`을 실행한다. 매번 새 실행 이름을 사용한다. 실행 디렉터리에 `SUCCESS`가 있어야 완료 결과다.

## 6. 산출물과 AI 사용 범위

| 위치 | 파일과 역할 |
|---|---|
| `ai_reference/pipeline/` | `input_snapshot.py`, `spark_session.py`, `clean_chargers.py`, `clean_vehicle_stock.py`, `clean_new_registrations.py`, `region_mapping.py`, `build_region_comparison.py`, `analysis.py`, `run_pipeline.py` |
| `ai_reference/database/`, `dashboard/` | `schema.sql`, `load.py`, `query.py`와 `dashboard/app.py` |
| `ai_reference/tests/` | `test_cleaning_samples.py`, `verify_completed_runs.py` |
| `ai_reference/` | `run_all.py`, `.gitignore`, `README.md`, 이 보고서 `FINAL_VERIFICATION.md` |
| `ai_reference/data/runs/verified_b_resumed/` 및 `verified_b_final/` | 각각 Parquet 9개, `ev_charging.duckdb`, `validation.json`, `source_hashes.json`, `SUCCESS`. 실행 결과는 로컬에 보존 |
| 로컬 Git 준비본 | 과제 폴더와 같은 상위 폴더의 `과제_참고Git`. 브랜치 `codex/ev-charging-ai-reference`, 기준 `main` 커밋 `f5d9c68` |

AI는 별도 참고 디렉터리의 Spark 정제·조인·분석, DuckDB 적재·조회, 기존 화면을 재사용한 Streamlit 연동, 재현 테스트와 이 보고서를 작성했다. 학생 작성물의 소유나 검증 범위를 이 참고본으로 확장할 수 없다. 3장 이내 제출 문서는 학생이 자신의 구현 범위를 명시하고 직접 작성한다. 1쪽에는 출처·기준일·질문, 2쪽에는 본인이 구현한 처리와 키·검증 근거, 3쪽에는 재현한 결과·보류 지역·해석 한계·AI 사용 내역을 정리할 수 있다. [참고 구현 안내](README.md)
