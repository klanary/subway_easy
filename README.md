# 지금출발

![server](https://github.com/klanary/subway_easy/actions/workflows/server.yml/badge.svg?branch=develop)
![android](https://github.com/klanary/subway_easy/actions/workflows/android.yml/badge.svg?branch=develop)

**"지금 출발하면 어느 열차를 탈 수 있지?"에 바로 답하는 서울 지하철 앱.**

> 저장소 이름은 `subway_easy`, 앱 이름은 지금출발(가칭)입니다. 서울시·서울교통공사와 무관한 비공식 프로젝트이고, 서울 열린데이터광장의 공개 데이터를 씁니다.

<table>
  <tr>
    <td align="center"><img src="android/app/src/test/screenshots/linemap_home_panel_daily_light.png" alt="홈: 노선도와 즐겨찾는 경로" width="200"></td>
    <td align="center"><img src="android/app/src/test/screenshots/sheet_realtime_light.png" alt="역 화면: 시청역의 방향별 다음 열차와 열차 위치" width="200"></td>
    <td align="center"><img src="android/app/src/test/screenshots/linemap_route_light.png" alt="경로: 노선도에 그린 길과 다음 열차, 알림 버튼" width="200"></td>
    <td align="center"><img src="android/app/src/test/screenshots/routine_edit_light.png" alt="루틴: 요일, 시각, 역까지 걷는 시간" width="200"></td>
  </tr>
  <tr>
    <td align="center">노선도 홈</td>
    <td align="center">역의 다음 열차</td>
    <td align="center">경로와 출발 알림</td>
    <td align="center">매일 타는 길 알림</td>
  </tr>
</table>

<sub>화면 테스트가 만든 사진이라 역과 시각은 예시입니다. 어두운 화면을 포함한 전체 사진은 <a href="android/app/src/test/screenshots/">여기</a>에 있습니다.</sub>

**[웹에서 바로 써 보기](https://jigeumchulbal-server.onrender.com/?station=시청)** · **[안드로이드 앱 받기](https://github.com/klanary/subway_easy/releases/tag/v0.1.6)** · [얼마나 맞나](#얼마나-맞나) · [구성](#구성) · [실행해 보기](#실행해-보기)

## 이게 뭔가요? (처음 보시는 분께)

출근길에 지하철 앱을 열면 정보가 너무 많아서, 정작 필요한 "내가 탈 열차가 몇 분 뒤에 오는지"를 찾기 어렵습니다. 지금출발은 그것만 크게 보여 줍니다.

- **역을 고르면 다음 열차를 큰 글씨로.** 호선·방향별로 다음 열차 두 대가 몇 분 뒤에 오는지, 어디행인지, 막차·급행인지 보여 줍니다. 역 이름이나 초성(`ㅅㅊ` → 시청)으로 찾습니다.
- **가는 길 찾기.** 출발역과 도착역(원하면 경유역)을 고르면, 실제 열차 시각표를 따라 가장 빨리 도착하는 경로를 환승 횟수별로 보여 줍니다. 구간마다 앞뒤 열차나 급행·일반을 골라 볼 수도 있습니다.
- **매일 타는 길은 루틴으로.** 요일과 시각을 정해 두면 그 시각부터 열차를 지켜보다가 "지금 출발하세요"라고 알려 줍니다. 놓치면 놓쳤다고 알려 줍니다.
- **노선도 위에서 끝까지.** 노선도에서 역을 누르고, 경로를 보고, 알림을 켜는 일이 아래 시트 한 장에서 이어집니다. 즐겨찾는 경로는 앱을 열자마자 다음 열차가 보입니다.

앱 안에서는 이렇게 이어집니다.

```mermaid
flowchart LR
    H["노선도 홈<br/>즐겨찾는 경로의 다음 열차"] -->|"역을 누른다"| S["역<br/>다음 열차 두 대"]
    S -->|"출발로 · 도착로"| R["경로<br/>노선도에 그린 길, 열차 고르기"]
    H -->|"한 번에"| A["'지금 출발하세요' 알림"]
    R --> A
    R -->|"루틴으로 만들기"| T["루틴<br/>요일·시각 지정"]
    T --> A
```

### 직접 써 보기

- **웹 화면(설치 불필요):** <https://jigeumchulbal-server.onrender.com/> — 역 이름을 검색하면 다음 열차가 나옵니다. 예: [시청역](https://jigeumchulbal-server.onrender.com/?station=시청)
  - 무료 서버라서 새벽 1시부터 5시까지는 잠들어 있습니다. 그때 처음 여는 분은 2~3분 기다릴 수 있습니다.
- **안드로이드 앱(안드로이드 8.0 이상):** [설치 파일 받기](https://github.com/klanary/subway_easy/releases/download/v0.1.6/jigeumchulbal-0.1.6.apk) (약 3MB) · [릴리스 설명](https://github.com/klanary/subway_easy/releases/tag/v0.1.6)
  - 스토어에는 올라 있지 않습니다. 폰에서 받은 파일을 열고, 물어보면 "출처를 알 수 없는 앱 설치"를 허용합니다. 소스에서 직접 빌드할 수도 있습니다([실행해 보기](#실행해-보기)).

### 알아 둘 점

노선마다 쓸 수 있는 데이터가 달라서, 기능이 닿는 범위도 다릅니다.

| 노선 | 실시간 도착 | 공식 시간표 | 열차 위치 수집(실측) | 경로 검색 |
|---|:---:|:---:|:---:|:---:|
| 1~9호선 | ✅ | ✅ | ✅ | ✅ |
| 경의중앙선, 공항철도, 경춘선, 수인분당선, 신분당선, 우이신설선, 서해선, 경강선, 신림선, GTX-A | ✅ | ❌ | ✅ | ✅ |
| 인천 1·2호선, 에버라인, 의정부경전철, 김포골드라인 | ❌ | ❌ | ❌ | ❌ |

공식 시간표가 없는 노선은 직접 모은 실측 시간표로 채우고, 실시간이 비는 방향도 시간표나 실측으로 채웁니다.

- 열차 시각은 서울시 공개 데이터와 직접 모은 운행 기록으로 만든 **참고용**입니다. 실제 운행과 다를 수 있습니다.
- 인천 1·2호선, 에버라인, 의정부경전철, 김포골드라인은 서울시가 실시간 정보를 주지 않아 "실시간 정보를 제공하지 않는 노선"으로 표시하고, 경로 검색에서도 뺍니다.
- 로그인이 없습니다. 루틴, 즐겨찾는 경로, 최근 검색은 휴대폰에 저장하고 서버에는 저장하지 않습니다. 안드로이드의 자동 백업을 켜 두었다면 본인의 구글 계정 백업에 들어갈 수 있습니다.
- 서버에는 열차를 찾는 데 필요한 것만 보냅니다. 물어본 역 이름과 시각, 그리고 [현재 위치에서]를 눌렀을 때 100m쯤으로 뭉갠 좌표입니다. 홈 첫머리의 즐겨찾는 경로도 다음 열차를 묻느라 두 역의 이름이 갑니다. 서버의 접속 기록에는 도착을 물은 역의 이름과 시각이 남습니다. 누가 물었는지 알 수 있는 IP와, 좌표, 검색어, 경로의 출발·도착역은 적지 않습니다.

---

## 개발자를 위한 소개

### 한 줄 요약

서울시 실시간 도착 API와 시간표 API가 못 주는 것(미래 열차, 시간표가 없는 노선, 열차 단위 경로)을, **열차 위치를 직접 수집해 만든 실측 시간표**와 **자체 RAPTOR 경로 검색**으로 채운 안드로이드 앱 + 중계 서버 + 데이터 수집 파이프라인.

### 얼마나 맞나

모아 둔 실제 운행 기록으로 되돌려 보며 쟀습니다. 지금 저장소에 있는 코드의 값이라, 아직 배포하지 않은 고침이 있으면 실제 서버와 다릅니다([배포 상태](docs/remaining-work.md)).

| 잰 것 | 위치로 셈하기 전 | 지금 | 어떻게 쟀나 |
|---|---|---|---|
| 역 화면의 첫 열차가 1분 안에 맞은 비율 | 51% | **85%** | 19개 노선 전 역, 12-25 저녁 네 순간, 약 5,000대 |
| 그때의 오차 중앙값 | 59초 | **14초** | 위와 같음. 평균은 132초 → 57초 |
| 위치로 셈한 다음 열차가 1분 안에 맞은 비율 | 34% | **85%** | 19개 노선, 아홉 날, 약 58만 번. 구간 시간은 시험하는 날보다 앞선 기록으로만 셈 |
| 신분당선 강남 → 판교 안내 | 37~44분, 환승 2번 | **13분대, 직통** | 금요일 아침·저녁, 토·일 낮 |

서울시가 주는 "몇 번째 전역" 문구 대신 열차의 위치와 번호로 도착을 계산하게 바꾼 결과입니다. 규칙을 다 고른 뒤에 처음 본 12-26 아침 열차 약 3,700대(신분당선 제외)에서도 51%에서 86%로 거의 같았습니다.

신분당선 강남 ↔ 판교에서 안내한 도착 시각은 절반이 실제와 46초 안, 91%가 5분 안이었습니다(평일 15일을 하루씩 빼고 시험, 방향마다 3,060번).

**아직 모자란 점**
- 서해선(56%), 경춘선(65%), 경의중앙선과 신분당선(67%)은 1분 안에 맞은 비율이 낮습니다.
- 서해선과 경춘선은 안내의 11%가 실제보다 3분 넘게 늦습니다. 12-26 아침에는 GTX-A가 41대 가운데 8대, 서해선이 12%였습니다. 이때는 열차를 놓칠 수 있습니다. 전체로는 3%쯤입니다.
- 위치로 셈할 수 없는 열차 10%는 시간표로 답하고, 이때 1분 안에 맞은 비율은 65%입니다.
- 경로의 도착 시각은 밤마다 노선별로 채점합니다([정확도 표](docs/ml/accuracy.md)). 12-25 하루의 첫 점수는 1분 안 58%, 3분 안 82%이고 1호선이 34%로 가장 낮습니다.
- 실제 도착도 서울시의 위치 기록에서 얻은 값입니다. 승강장에서 시계로 잰 것이 아닙니다.

자세한 표: [다음 열차 도착 평가](docs/ml/2026-12-25-now-eval.md), [열차 위치 계산 평가](docs/ml/2026-11-22-position-eval.md), [신분당선 운행표](docs/ml/2026-12-shinbundang-trips.md)

### 데이터가 틀릴 때

공공 API의 값은 그대로 믿기 어려웠습니다. 찾아서 고친 것 가운데 넷입니다. 나머지는 [알려진 이슈](docs/measurements/seoul-api-known-issues.md)에 있습니다.

- **신분당선 운행의 대부분이 사라짐.** 열차 번호 하나가 하루에 여러 번 오가는데 번호마다 한 번만 저장하고 있었습니다. 운행을 나누는 규칙을 새로 만들고 원본 응답에서 되살렸습니다.
- **성수역에서 아직 탈 수 있는 막차를 숨김.** 2호선은 모두 "성수행"으로 오고 성수에서 번호만 바꿔 계속 달립니다. 정말 끝나는 열차와 가르는 규칙을 막차 시간대의 실제 기록 53번으로 되돌려 확인했습니다.
- **급행이 서지 않는 역에서 타라고 함.** 공식 시간표는 1호선 급행이 지나가는 역에도 줄을 줍니다. 1호선 경로의 20%가 이 때문에 틀렸습니다. 도착이 빈 줄은 지나가는 역이라는 것을 12일치 기록으로 확인하고 뺐습니다.
- **오지 않을 열차가 다음 열차로 나옴.** 구로에서 끝난 열차가 의정부의 다음 열차로 옵니다. 운행표의 정차 순서로 가려냅니다.

### 구성

```mermaid
flowchart LR
    subgraph 외부["서울 열린데이터광장"]
        A1["실시간 도착정보"]
        A2["역별 시간표 (1~9호선)"]
        A3["실시간 열차 위치 (19개 노선)"]
    end
    subgraph VM["상시 가동 VM (ml/)"]
        C["수집기<br/>30초마다 위치 수집"] --> DB[("collector.sqlite")]
        DB --> N["밤 작업<br/>실측 시간표 + 시간표 변경 감지"]
        T["공식 시간표<br/>매일 받기"] --> N
        N --> P["운행표 만들기·내보내기<br/>(매일 03:30)"]
    end
    A3 --> C
    A3 -->|"[지금] 도착 계산"| S
    A2 --> T
    P -->|GitHub 릴리스<br/>measured-timetable| S
    subgraph 서버["중계 서버 (server/app, FastAPI)"]
        S["운행표 보관 + RAPTOR 경로 검색<br/>역 검색 · 도착 · 시간표 · 지표"]
    end
    A1 --> S
    S -->|REST /v1/*| M["안드로이드 앱<br/>(android/, Kotlin + Compose)"]
    S --> W["웹 화면 (/)"]
```

| 부분 | 위치 | 하는 일 |
|---|---|---|
| 안드로이드 앱 | `android/` | 노선도 홈, 역 시트, 검색, 경로·열차 고르기, 루틴, 승차·하차 알림. Kotlin, Jetpack Compose, minSdk 26 |
| 중계 서버 | `server/app/` | 외부 API를 한곳에서 받아 앱에 맞게 가공. 캐시, 호출 한도 보호, 요청 제한, 경로 검색. Python 3.12, FastAPI |
| 수집·분석 파이프라인 | `server/ml/` | 열차 위치를 모아 실측 시간표를 만들고, 공식 시간표가 바뀌었는지 판단하고, 서버가 쓸 운행표를 내보냄. VM에서 systemd 타이머로 돔 |
| 문서 | `docs/` | 설계 스펙, 구현 계획, 학습 노트, 측정 결과 |

### 기술적으로 볼 만한 것

- **자체 경로 검색(RAPTOR).** 길찾기 API를 쓰지 않고 운행표로 직접 계산합니다. 환승 횟수마다 가장 빠른 경로를 최대 5개 내며(파레토), 급행이 서지 않는 역에서는 내리지 않습니다. 순수 모듈이라 외부 호출이 없습니다. 검색 한 번이 개발 PC에서 중앙값 2.8ms입니다. 결과를 바꾸지 않고 8.3ms에서 줄였습니다([잰 방법](docs/measurements/2026-12-25-route-search-speed.md)). → `server/app/services/raptor.py`, `docs/superpowers/specs/2026-11-18-own-routing-design.md`
- **실측 시간표.** 공식 시간표가 없는 노선은 위치 API의 도착·출발 이벤트를 모아 (요일 구분, 호선, 방향, 역)별 출발 시각표를 만듭니다. 열차 번호가 날마다 같은 노선은 번호로, 아닌 노선은 시각으로 묶습니다. 서서 가는 급행과 서지 않고 지나가는 급행도 가려냅니다. → `server/ml/b1.py`, `docs/ml/`
- **시간표 변경 감지.** 공식 시간표가 없는 노선은(신분당선 제외) 관측이 사흘 이어서 달라졌을 때 알립니다. 1~9호선은 공식 시간표를 매일 받아 달라진 단위를 후보로 두고, 그날 관측이 옛·새 시간표 가운데 어느 쪽에 맞는지 표를 세어 확정합니다. 확정은 Discord로 알리기만 하고 실측 시간표를 저절로 바꾸지는 않습니다. 파업 지연이 변경으로 확정된 적이 있어서입니다([점검](docs/ml/2026-12-23-change-detection-review.md)). → `server/ml/changes.py`, `server/ml/official.py`, `docs/ml/timetable-changes.md`
- **데이터 출처 폴백.** 한 방향이 실시간이 없으면 공식 시간표로, 그것도 없으면 실측 시간표로 채우고 응답에 출처(`realtime`·`timetable`·`measured`)를 표시합니다. 열차마다의 근거는 `basis`에 따로 적습니다(위치로 셈했으면 `position`).
- **앱 용량.** 배포용 앱에서 안 쓰는 코드를 빼(R8) 설치 파일을 10.4MB에서 2.9MB로 줄였습니다. 자주 쓰는 흐름의 코드 목록(기준 프로필)도 넣고, 켜지는 시간을 전후로 쟀습니다([결과](docs/measurements/2026-12-25-app-size-and-start.md)). → `android/baselineprofile/`
- **비용.** 한 달 18~19달러쯤(어림)이고 전부 수집용 VM의 값입니다. 서버는 기록을 저장하지 않아 무료로 돕니다([비용과 설계](docs/cost.md)).
- **외부 API 예절.** 같은 역을 함께 묻는 사람은 한 번만 부르는 TTL 캐시, IP마다의 요청 제한, 키를 가린 로그. 하루 호출 한도를 정해 두면 넘기 전에 멈춥니다(`QuotaGuard`, 지금 키는 한도가 없어 꺼 둠). → `server/app/cache/`, `server/app/clients/http.py`
- **테스트.** 서버와 수집기 1,262개, 앱 589개(2026-12-26). 코드를 바꿔 올릴 때마다 GitHub Actions에서 돕니다. 앱 화면은 상태마다 밝은·어두운 사진을 남깁니다.
- **작게 나눈 기록.** 구현 작업마다 설계 → 계획 → 테스트 먼저(TDD) → 학습 노트 순으로 남깁니다. → `docs/superpowers/`, `docs/learning/`

**다음 열차를 어디서 채우나** — 방향마다, 앞 단계에 없을 때만 다음 단계로 넘어갑니다. 응답의 `source`가 어느 단계였는지 알려 줍니다.

```mermaid
flowchart TD
    Q["역의 방향별 다음 열차"] --> R{"서울시 실시간 도착이 있나?"}
    R -->|있음| RT["realtime (실시간)<br/>열차 위치와 운행표로 시각을 바로잡고,<br/>빠진 열차를 채운다"]
    R -->|없음| TT{"1~9호선인가?"}
    TT -->|예| OF["timetable (공식 시간표)"]
    TT -->|아니오| ME{"실측 시간표가 있나?"}
    ME -->|있음| MS["measured (실측)"]
    ME -->|없음| NO["none (정보 없음)"]
```

**VM의 하루** — 수집기가 05:00부터 다음 날 01:00까지 돌고, 그 뒤 새벽에 정리 작업이 차례로 돕니다(KST, systemd 타이머).

```mermaid
timeline
    title 수집 서버 VM의 하루
    05시 : 열차 위치 수집 시작, 30초마다, 19개 노선
    01시 : 수집 끝
    01시 30분 : 공식 시간표 받기, 1~9호선
    02시 10분 : 수집 DB 백업
    02시 40분 : 밤 작업, 실측 시간표 만들기와 변경 감지
    03시 30분 : 운행표를 GitHub 릴리스로 내보내기
```

**시간표가 바뀌었다는 걸 어떻게 확정하나** — 한 번 이상해 보인 것만으로는 바꾸지 않고, 다른 날 관측으로 다시 확인합니다. 하루이틀의 사고·지연은 "해제"로 걸러집니다.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> 의심: 관측이 지금 시간표와 다름
    의심 --> 확정: 사흘 이어서 똑같이 다름
    의심 --> 해제: 정상으로 돌아옴
    [*] --> 후보: 공식 시간표가 달라짐
    후보 --> 확정: 관측이 새 시간표에 맞음
    후보 --> 후보: 판단 못 함, 다음 같은 요일에 다시
    후보 --> 만료: 여러 번 봐도 못 정함
```

### 서버 API

| 메서드·경로 | 설명 |
|---|---|
| `GET /health` | 상태 확인 |
| `GET /v1/stations/search` | 역 검색(이름·초성) |
| `GET /v1/stations/nearest` | 좌표에서 가장 가까운 역 |
| `GET /v1/stations/{id}/arrivals` | 방향별 다음 열차(실시간, 없으면 시간표·실측으로 대체) |
| `GET /v1/stations/{id}/timetable` | 역 시간표(시각 지정 가능). 경로 검색과 같은 운행표에서 읽음 |
| `GET /v1/routes` | 역 → (경유역) → 역 경로, 구간마다 후보 열차 포함 |
| `GET /v1/accuracy` | 운행표로 안내한 도착이 실제와 얼마나 맞았나(노선별, 최근 28일) |
| `GET /v1/metrics` | 지표. `METRICS_TOKEN`을 정해 두고 `X-Metrics-Token` 헤더를 보내야 보임(아니면 404) |

자세한 요청·응답 형식은 `/docs`(FastAPI 자동 문서, [배포된 서버의 것](https://jigeumchulbal-server.onrender.com/docs))에 있습니다.

### 실행해 보기

**서버**(Python 3.12 이상)

명령은 Git Bash, macOS, 리눅스의 셸에 맞췄습니다. macOS와 리눅스에서는 `.venv/Scripts/python`을 `.venv/bin/python`으로 바꿉니다.

```bash
cd server
python -m venv .venv
.venv/Scripts/python -m pip install -c requirements.txt -e ".[dev]"
cp .env.example .env                              # 키를 채운다(아래)
.venv/Scripts/python -m pytest -q -n auto         # 테스트: 키 없이 돈다(기록한 응답 사용)
.venv/Scripts/python -m uvicorn app.main:app --reload
```

- 서버는 `SEOUL_REALTIME_API_KEY`(실시간 도착) 하나만 씁니다. `SEOUL_OPENAPI_KEY`(일반 인증키)는 VM의 시간표 받기와 역 정보 스크립트가 씁니다. 두 키는 [서울 열린데이터광장](https://data.seoul.go.kr)에서 발급합니다. 키 값은 저장소에 넣지 않습니다(`server/.env`는 커밋 대상이 아닙니다).
- 시간표와 경로 검색은 서버가 GitHub 릴리스 `measured-timetable`에서 받는 운행표로 답합니다. 받기 전에는 저장소에 든 사본(`server/data/trips_seed.json.gz`)을 씁니다(기본 주소는 이 저장소의 릴리스, `MEASURED_BASE_URL`로 바꿈, 비우면 실측을 쓰지 않음).

서버를 띄우면 `http://localhost:8000`에서 열립니다. 에뮬레이터 안의 앱은 PC의 `localhost`를 `10.0.2.2`로 부르므로, `local.properties`의 `server.baseUrl`은 `http://10.0.2.2:8000/`로 둡니다.

```mermaid
flowchart LR
    K["server/.env<br/>서울시 인증키"] --> SRV["서버<br/>localhost:8000"]
    APP["에뮬레이터의 앱<br/>서버 주소는 10.0.2.2:8000"] -->|"10.0.2.2 = PC의 localhost"| SRV
```

**안드로이드 앱**(Android Studio 또는 JDK 17 + Android SDK)

```bash
cd android
cp local.properties.example local.properties   # server.baseUrl을 서버 주소로 (에뮬레이터에서 PC의 서버는 http://10.0.2.2:8000/)
./gradlew testDebugUnitTest assembleDebug
```

배포용 설치 파일은 Windows에서 `.\android\release.ps1`로 만듭니다. 서명 키는 저장소 밖(`~/keys/jigeumchulbal.jks`)에 두고, 비밀번호는 실행할 때마다 묻습니다. 줄인 이름을 되돌리는 표(`mapping-<버전>.zip`)도 키 옆에 남깁니다.

**수집 파이프라인**(`server/ml/`)은 VM에 올려 돌리는 용도입니다. 설치와 운영은 [수집기 안내](docs/ml/collector.md)와 [시간표 변경 감지 안내](docs/ml/timetable-changes.md)를 봅니다. 이 부분은 일반 인증키 말고도 위치 API 키가 따로 필요합니다.

## 저장소 구조

```
subway_easy/
├─ android/                 안드로이드 앱 (Kotlin, Jetpack Compose)
├─ server/
│  ├─ app/                  중계 서버 (Python, FastAPI)
│  ├─ ml/                   열차 위치 수집, 실측 시간표, 변경 감지 (VM에서 실행)
│  ├─ scripts/              역 데이터·노선도 만드는 일회성 스크립트
│  ├─ data/                 역 기준 데이터(stations.sqlite), 노선도 원본
│  └─ tests/                서버·수집 파이프라인 테스트
├─ docs/
│  ├─ principles/           제품·디자인·보안 원칙
│  ├─ superpowers/specs/    설계 스펙
│  ├─ superpowers/plans/    구현 계획
│  ├─ ml/                   수집기·시간표 변경 감지 운영 안내, 예측 설계
│  ├─ analysis/             외부 API 확인 결과
│  ├─ measurements/         속도와 부하 시험, 실기기 점검표, API에서 찾은 문제
│  ├─ gallery/              서울 열린데이터광장 활용 사례 신청 자료
│  └─ learning/             학습 노트
├─ .github/
│  ├─ workflows/            시험(server, android), 배포(deploy), 라이브러리 목록(dependencies), VM 감시(vm-watch)
│  └─ ISSUE_TEMPLATE/       버그 템플릿
└─ render.yaml              서버 배포 설정(Render)
```

## 문서

| 궁금한 것 | 볼 문서 |
|---|---|
| 무엇을 기준으로 정하나 | [제품 원칙](docs/principles/product.md), [디자인 원칙](docs/principles/design.md), [보안 원칙](docs/principles/security.md) |
| 무엇을 왜 만드나(처음 설계) | [1차(MVP) 설계 스펙](docs/superpowers/specs/2026-11-02-jigeumchulbal-mvp-design.md), [간단한 지하철 앱으로 다시 설계](docs/superpowers/specs/2026-11-12-simple-subway-redesign.md) |
| 경로는 어떻게 계산하나 | [경로 직접 계산 설계](docs/superpowers/specs/2026-11-18-own-routing-design.md), [열차 고르기 설계](docs/superpowers/specs/2026-11-18-train-picker-design.md) |
| 실측 시간표는 어떻게 만들고 앱에 오나 | [열차 도착 예측·수집 설계](docs/ml/2026-11-13-train-eta-model-plan.md), [실측 시간표 연결 설계](docs/superpowers/specs/2026-11-17-measured-timetable-serving-design.md), [수집기 운영](docs/ml/collector.md), [시간표 변경 감지 운영](docs/ml/timetable-changes.md) |
| 외부 API는 실제로 어떻게 응답하나 | [외부 API 확인 결과](docs/analysis/api-verification.md), [알려진 이슈](docs/measurements/seoul-api-known-issues.md) |
| 어떤 순서로 만들었나 | [구현 계획 목록](docs/superpowers/plans/README.md), [학습 노트](docs/learning/README.md) |
| 얼마나 빠른가 | [경로 검색 속도와 서버 부하](docs/measurements/2026-12-25-route-search-speed.md), [앱 용량과 켜지는 시간](docs/measurements/2026-12-25-app-size-and-start.md), [밤 작업과 도착 계산](docs/measurements/2026-12-25-less-repeated-work.md) |
| 얼마가 드나 | [운영 비용](docs/cost.md) |
| 무엇이 남았나 | [남은 일과 새로 찾은 문제](docs/remaining-work.md), [서울시 지하철 API 알려진 이슈](docs/measurements/seoul-api-known-issues.md) |

## 데이터 출처

| 데이터 | 출처 | 쓰는 곳 |
|---|---|---|
| 실시간 도착정보 | 서울 열린데이터광장 | 역 화면의 "다음 열차" |
| 역별 시간표(1~9호선) | 서울 열린데이터광장 | 운행표 만들기(VM), 변경 감지 |
| 실시간 열차 위치정보 | 서울 열린데이터광장 | 다음 열차의 도착 계산(서버), 실측 시간표 만들기(수집기) |
| 역사마스터, 지하철역 정보 | 서울 열린데이터광장 | 역 기준 데이터(`stations.sqlite`) |
| 실측 시간표·구간 시간 | 위치 수집으로 직접 만듦 | 시간표가 없는 노선, 경로 계산 |
| 노선도 | 직접 그린 "수도권 철도 노선도 아틀라스 에디션"(`server/data/raw/linemap_atlas.svg`) | 앱 홈 화면. `server/scripts/build_linemap.py`가 역 위치표를 만든다 |

## 라이선스

코드는 [MIT 라이선스](LICENSE)입니다. 저작권 표시만 남기면 자유롭게 쓰고 고치고 나눌 수 있습니다.

다음은 MIT가 아니라 각자의 조건을 따릅니다.

- 글꼴 Pretendard: [SIL Open Font License 1.1](android/third_party/pretendard/LICENSE.txt)
- 역 정보와 시간표 등 서울시 자료: [서울 열린데이터광장](https://data.seoul.go.kr/)의 자료별 이용 조건

<details>
<summary>배포·운영 메모 (서버를 직접 운영하는 사람용)</summary>

- 서버: https://jigeumchulbal-server.onrender.com (Render 무료 요금제, `render.yaml` 블루프린트, `develop` 브랜치, 2026-11-12). 공개 저장소 주소로 연결해 자동 배포는 꺼져 있다. 새 커밋은 GitHub의 `deploy` 작업(`gh workflow run deploy --ref develop`)으로 올린다. 서버 시험을 통과해야 배포되고, `/health`의 `commit`으로 새 코드가 떴는지 확인한다.
- 키 `SEOUL_REALTIME_API_KEY`는 대시보드 환경 변수에만 있다. `SEOUL_OPENAPI_KEY`는 시간표를 운행표에서 읽으면서(2026-12-24) 서버가 쓰지 않는다. 카카오 키는 경로를 직접 계산하면서(2026-11-18) 쓰지 않는다.
- 경로: VM이 매일 03:30에 올리는 열차 운행표(릴리스 `measured-timetable`의 `trips-…`)로 서버가 RAPTOR 검색을 한다. 역 시간표도 같은 운행표에서 읽는다(2026-12-24). 받기 전에는 저장소에 든 사본을 쓰고, 사본도 못 읽으면 경로 요청이 503("경로 정보를 준비 중이에요")이다.
- 열차 고르기: 경로 응답의 지하철 단계마다 후보 열차(고른 열차 30분 전~2시간 뒤, 최대 40대)가 붙는다. 경로 시트에서 구간마다 [이전]/[다음]·급행/일반을 고르면 앱이 바로 다시 계산한다. 바꾼 구간만 고정하고, 뒤 구간은 앞 열차가 내린 뒤 탈 수 있는 첫 열차로 맞추며, 고정한 구간끼리 어긋나면 경고한다. [출발할 때 알려 주기]은 고른 첫 열차에 맞추고, 놓치면 "고른 열차를 놓쳤어요"로 끝난다. 루틴은 고른 열차를 저장하지 않는다.
- 실측 시간표: 서버는 `MEASURED_BASE_URL`(기본: 이 저장소 릴리스 `measured-timetable`)에서 VM 결과물을 6시간마다 받는다. 비우면 실측을 쓰지 않는다(2026-11-18).
- 지표(`/v1/metrics`)는 대시보드 환경 변수 `METRICS_TOKEN`을 정해 두고, 같은 값을 `X-Metrics-Token` 헤더로 보내야 보인다. 정하지 않으면 404다(2026-11-17).
- 2026-11-12 배포 직후 확인: `/health`, 역 검색, 영등포구청 실시간 도착, 마포→공덕 경로, 영등포구청 5호선 시간표 모두 정상.
- 앱은 `android/local.properties`의 `server.baseUrl`을 이 주소로 둔다. 무료 서버는 쉬다가 깨어나는 데 2~3분 걸릴 수 있다. VM이 05:00~00:50에 10분마다 불러 깨워 둔다.

</details>
