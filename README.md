# EV Charging Gap Analytics · 전기차 충전 인프라 공급 격차

지역별로 **등록 전기차에 비해 충전기가 얼마나 설치돼 있는지**, 그중 **일반 운전자가 이용할 수 있는 공급과 급속 공급은 어느 정도인지** 비교하는 로컬 분석 프로젝트다. 지역별 충전시설 확충 후보를 검토하는 담당자와 분석 과정을 재현하려는 학습자를 대상으로 한다.

**이 패키지의 실행 결과는 AI 학습용 참고 구현에서 산출했다.** 실행할 진입점은 `ai_reference/run_all.py`, 화면은 `ai_reference/dashboard/app.py`다. 학생 제출용 구현의 증거와 교수 안내문 대조표는 별도로 확인한다. [최종 검증 보고서](ai_reference/FINAL_VERIFICATION.md) · [패키지 검수 기록](docs/PACKAGE_CHECK.md) · [학생 보고서 작성 근거](docs/REPORT_GUIDE.md)

## 실제 화면

전국 요약에서는 운행 전기차 CSV 원본 합계와 확정 행의 소계, 설치된 충전기와 그 안에서 일반 이용 가능·즉시 사용 가능한 수를 함께 확인할 수 있다. 다음 화면은 2026-12-06 수집 결과를 담은 실제 DB에서 촬영했다.

![전국 요약 화면. 등록 전기차 719,039대와 설치 충전기 528,488기](docs/images/dashboard_overview.png)

![지역 비교 화면. 시도별 설치 충전기 1기당 등록 전기차 수](docs/images/dashboard_regions.png)

화면은 전국 요약, 지역 비교, 이용 제한, 급속 충전, 신규등록, 데이터 품질의 6개 탭으로 구성된다. 기본 화면에서 Plotly 차트 7개가 표시된다. 조회 모듈이 저장된 DB 결과를 읽고, Streamlit은 선택한 지역과 수준을 표시한다.

## 설치와 실행

이 브랜치에서는 소스, 검수 결과와 실제 화면을 확인할 수 있다. 아래 명령은 원본 XML·CSV, 지역 매핑 자료와 검증된 DuckDB를 갖춘 **로컬 패키지 루트**에서 실행한다. GitHub에서 복제했다면 화면 조회에는 검증된 DB가, 원본부터 다시 계산할 때는 입력 자료가 필요하다.

Windows PowerShell을 사용한다. 검증 환경은 Python 3.12.10, Java JDK 21.0.12, PySpark 4.3.0, DuckDB 2.0.1, Streamlit 1.68.0, Plotly 7.2.0이다. 보존 자료를 사용하는 실행에는 공공데이터 API 인증키가 필요하지 않다. 다른 PC에서 처음 설치할 때는 Python·JDK와 Python 패키지를 별도로 준비한다. [고정 의존성](requirements.txt)

새 환경에서만 가상환경을 만들고 의존성을 설치한다.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
```

**DB로 화면만 보기**에는 Spark 재실행이나 Java 실행이 필요하지 않다. 실행한 터미널을 열어 두고 브라우저에서 `http://localhost:8501`에 접속한다. `Ctrl+C`로 종료한다.

```powershell
$env:EV_REFERENCE_DB_PATH = (Resolve-Path .\ai_reference\data\runs\verified_b_final\ev_charging.duckdb).Path
.\.venv\Scripts\python.exe -m streamlit run .\ai_reference\dashboard\app.py --server.address 127.0.0.1 --server.port 8501
```

**원본부터 전체 실행**하려면 기존 가상환경과 JDK를 활성화하고 사용하지 않은 실행 이름을 지정한다. 실행 폴더에는 Parquet 9개와 `ev_charging.duckdb`, `validation.json`, `source_hashes.json`, 완료 표시 `SUCCESS`가 생긴다. 기존 결과와 새 결과를 직접 비교할 수 있다.

```powershell
. .\scripts\Use-Environment.ps1 -RuntimePath (Join-Path $env:TEMP 'ev-charging-package-runtime')
python .\ai_reference\run_all.py --run-id local_01
python .\ai_reference\tests\verify_completed_runs.py .\ai_reference\data\runs\verified_b_final --compare .\ai_reference\data\runs\local_01
```

기본 JDK 경로가 PC와 다르면 환경 설정 명령에 `-JavaHome '설치한 JDK 폴더'`를 추가한다. Windows의 Spark 실행용 임시 연결은 공백·한글이 없는 경로를 사용하며 가상환경별로 다른 이름을 지정한다. 실행 정책 차단 시 해당 터미널에만 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`를 적용할 수 있다. 기본 전체 실행은 보존 파일을 사용한다. 새 수집을 선택할 때만 기존 수집기와 `.env.example`의 환경변수가 필요하다. [수집기 사용 안내](ai_reference/README.md)

## 입력 데이터와 기준 시점

| 원천 | 보존 범위 | 분석 단위 |
|---|---|---|
| 한국환경공단 충전소 정보 | 2026-12-06 전국 XML 54페이지, 532,442기, 고유 충전소 101,691개 | `(statId, chgerId)`당 한 행. 위치·유형·접근제한·수집 당시 상태. [공식 API](https://www.data.go.kr/data/15076352/openapi.do) |
| 한국교통안전공단 전기차 등록대수 | 2025-04-07 운행차량 기준 CSV, MS949, 508행 × 8열, 지역명 254개 | 지역·용도별 운행 차량 수. 원본 합계 719,039대, 보류 행을 제외한 소계 717,666대. [공식 CSV](https://www.data.go.kr/data/15142951/fileData.do) |
| 한국교통안전공단 신규등록정보 | 2025-01~2026-11, 전기 연료 코드 5, 정상 XML 409개 | 월별 전국 응답 23개와 광역 지역 응답 386개. 미수신 5칸은 NULL. [공식 API](https://www.data.go.kr/data/15059401/openapi.do) |

별도로 보존한 상태 API 표본은 서울(`zcode=11`) 5분 범위 629행이다. 전국 즉시 사용 가능 수는 전국 충전소 정보 54페이지에 포함된 상태값으로 계산했다.

## 구성과 데이터 흐름

`collector/` → `data/raw/`와 루트 CSV → `ai_reference/pipeline/`에서 Spark 정제·결합·지표 산출 → Parquet → `ai_reference/database/`에서 DuckDB 적재·재조회 → `ai_reference/dashboard/app.py`에서 시각화.

| 구성 | 실제 파일과 역할 |
|---|---|
| 수집과 원본 | `collector/`에 충전소·충전기 상태·신규등록 수집기 3개. `data/raw/`에 XML·요청 이력, 루트에 등록대수 CSV, `data/reference/`에 공식 코드와 지역별 대조 자료 |
| Spark | `ai_reference/pipeline/`에서 37개 원본 충전기 필드와 ID 앞자리 0을 보존한다. 별도 컬럼에 좌표·용량·연도·일시를 변환하고 결측, 변환 실패, 값 이상을 구분한다. 신규등록은 전국과 광역 범위를 구분한다. |
| 저장과 조회 | `ai_reference/database/load.py`가 고유키를 검증하고 트랜잭션으로 저장한다. `query.py`가 다시 연 DB를 읽는다. Windows에서는 Spark가 계산한 결과를 Arrow로 전달해 Parquet을 쓴다. |
| 화면과 테스트 | `ai_reference/dashboard/`가 공통 `dashboard/app.py`의 표시 기능을 재사용한다. `ai_reference/tests/`에 참고본의 품질·재현 검사가 있다. 루트 `tests/`에는 공통 인터페이스 검사와 학생 XML 로더용 별도 검사가 있다. |

### 지역을 결합한 방법

충전기와 차량을 각각 **비교 수준과 공통 지역 ID당 1행**으로 집계하고 `(level, region_id)`로 전체 외부 조인했다. 시도 16곳과 시군구·비교 묶음 228곳에서 한쪽에만 있는 결합 키와 중복 키가 각각 0건이었다. 두 수준의 합계는 별도로 계산한다.

- 옛 인천 중구·동구 ↔ 제물포구·영종구, 옛 서구 ↔ 서해구·검단구를 각각 하나의 묶음으로 비교했다. 광주·전남 시군구는 확인된 1:1 대응, 광역은 공통 경계를 썼다. 시와 하위 비자치구 차이 97,981행은 공통 상위 시에 배정했다. [지역 매핑 구현](ai_reference/pipeline/region_mapping.py)
- 관할 충돌 432행, 주소의 공식 지역명 미매칭 31,456행, 주소 결측 1행 등 **31,889행은 지역 순위에서 보류**했다. 이 중 설치 31,888기, 일반 이용 가능 4,127기, 즉시 사용 가능 3,101기는 각각 전국 지표에 포함했다. [검수 세부표](docs/PACKAGE_CHECK.md)
- 성주군 두 표기와 부천시 미배정 1대는 원본 수량을 보존했다. 해당 지역의 차량 대비 지표는 보류했다. 신규등록의 2026년 7~11월 전남 지역 코드 14 미수신과 지역 코드 05의 개편 후 관할 미확인도 분리했다. [등록대수 정제](ai_reference/pipeline/clean_vehicle_stock.py) · [신규등록 정제](ai_reference/pipeline/clean_new_registrations.py)

### DuckDB 구조

| 테이블 | 행 수 | 한 행의 의미 |
|---|---:|---|
| `chargers_clean` | 532,442 | 스냅샷·충전소 ID·충전기 ID |
| `vehicle_stock_clean` | 508 | 기준일·원본 지역·연료·용도 |
| `new_registrations_clean` | 414 | 월·지역·연료의 예상 조합. 미수신 5칸 포함 |
| `region_mapping` | 523 | 출처와 원본 지역 키에 대응하는 비교 지역 |
| `region_comparison`, `regional_analysis` | 각각 244 | 시도 또는 시군구·묶음의 지역별 결합 수치 및 분석 지표 |
| `overview_summary`, `charger_status_distribution` | 1, 6 | 전국 스냅샷 요약, 설치 충전기의 상태별 수 |
| `data_quality_summary`, `run_metadata` | 70, 4 | 검증 항목별 결과와 실행 기준일 등 메타데이터 |

뷰 4개는 지역 공급, 이용 접근성, 급속 공급, 월별 신규등록을 제공한다. [테이블 키·뷰 정의](ai_reference/database/load.py)

## 결과 해석과 한계

| 질문 | 확인한 결과 |
|---|---|
| 설치 충전기 1기당 등록 전기차가 가장 많은 지역 | 전남 신안군 **45.14대**. 등록 7,628대 ÷ 설치 169기. 등록대수 확정 지역 226곳 기준 |
| 설치 대비 일반 이용 가능 비율이 가장 낮은 지역 | 부산 북구 **14.74%**. 일반 이용 가능 384기 ÷ 설치 2,605기. 비교 지역 228곳 기준 |
| 등록 전기차 1,000대당 확인된 급속 충전기가 가장 적은 지역 | 전남 신안군 **6.29기**. 급속 48기 ÷ 등록 7,628대 × 1,000. 226곳 기준 |

전국 설치 528,488기 중 일반 이용 가능은 188,283기, 그중 수집 당시 즉시 사용 가능은 145,285기다. 세 지표는 포함 관계다. 차량과 충전기의 기준일이 다르며 실제 대기시간·충전 수요·시간대별 혼잡은 관측하지 않았다. 급속은 확인된 유형 코드 기준이며, 지역 미배정 충전기의 실제 분포에 따라 순위가 달라질 수 있다. 신규등록은 2026년 10월 전국 35,260대에서 11월 31,946대로 9.40% 감소했다. 공급 스냅샷이 한 시점뿐이어서 공급 증감과의 관계는 미확인이다.

## AI 사용과 제출 범위

Codex가 `ai_reference/`의 Spark 정제·결합·집계·분석, DuckDB 적재·조회, 화면 연동, 검증 코드와 기술 보고서를 작성했다. 이번 정리에는 패키징·실제 화면 캡처·README·제출 준비 근거표에도 AI를 사용했다. 교수 안내문은 수집·시각화와 학생이 직접 구현해야 하는 핵심 영역을 구분한다. 점검한 과제 루트의 학생용 `pipeline/`, `database/`는 비어 있었다. 학생 제출 여부는 본인이 작성한 소스·실행 기록·3장 이내 문서를 기준으로 확인해야 한다. [교수 안내문 대조표](docs/REPORT_GUIDE.md)
