# 코드 이력 되살리기와 세 노선 오류 고치기 — 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** GitHub을 Claude 표시가 있는 원래 이력으로 되돌리고, 공항철도·2호선 성수지선의 반대 방향, 신림선 실시간 누락, 신분당선 경로 오류를 고친다.

**Architecture:** 방향은 서버가 도착 정보를 읽는 곳에서 함수 하나(`arrival_direction`)로 바로잡는다. 신분당선은 밤 작업이 원본 응답을 운행으로 나누고(`ml/passes.py`), 여러 날을 운행째 묶어(`ml/pass_groups.py`) 지금의 실측 시간표·운행표 길에 태운다. 수집 프로그램, 서버의 조회 코드, 앱은 바꾸지 않는다.

**Tech Stack:** Python, FastAPI, SQLite, pytest·respx, ruff, GitHub CLI.

**Spec:** [설계](../specs/2026-12-18-history-and-three-lines-design.md) (사용자 승인 2026-12-18)

## Global Constraints

- **[승인]** 단계는 그 자리에서 사용자에게 무엇을 어디에 하는지 말하고 답을 받은 뒤에만 한다: GitHub에 올리기, VM 바꾸기. VM에서 읽기만 하는 것은 해도 된다. Render 배포는 사용자가 누른다.
- 키 값은 화면·저장소·답변에 적지 않는다. VM 접속 명령은 `docs/ml/collector.md` §2에 있다.
- 커밋 끝에 `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`(실제로 일한 모델 이름), PR 설명 끝에 `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.
- 신분당선을 뺀 모든 노선의 역 시간표·구간 시간·운행표는 같은 입력에서 고치기 전과 똑같아야 한다.
- 실제 열차 번호가 아닌 값(운행 이름, 묶음 이름)은 서버와 앱에 보내지 않는다.
- `MIN_DAYS = 3`, `STALE_DAYS = {1: 3, 2: 2, 3: 2}`는 바꾸지 않는다(사용자 결정).
- VM 작업은 낮(05:30~24:00)에 `nice -n 19`로 한다. 01:00~04:00에는 VM을 건드리지 않는다.
- 코드 주석·문서·커밋 메시지는 한국어, 쉬운 말. 명령은 `server/`에서 `.venv/Scripts/python -m pytest -q`, `.venv/Scripts/python -m ruff check .`, `.venv/Scripts/python -m ruff format .`.
- 작업마다 전체 테스트와 ruff가 통과한 뒤 커밋한다.

## Review Focus

1. **수집이 몇 시간 빠진 날**이 있어도 그 시간대의 신분당선 열차가 시간표에서 사라지지 않는다. → Task 9 `test_days_without_collection_are_not_counted`
2. **정자에서 끝나는 막차**를 광교까지 가는 열차로 보여 주지 않는다. → Task 10 `test_last_train_stops_at_its_own_destination`
3. **원본이 통째로 없는 날**에 이미 저장한 신분당선 기록이 지워지거나 밤 작업이 실패하지 않는다. → Task 8 `test_extract_day_keeps_rows_when_raw_is_gone`
4. **행선지가 비어 오는 기록**이 있어도 멈추지 않고 운행을 나눈다. → Task 8 `test_missing_destination_does_not_break`
5. **본선과 지선이 같은 방향 이름을 쓰는 역**(성수·신도림)에서 본선 열차의 이전·다음 역이 지선 역으로 바뀌지 않는다. → Task 4 `test_mainline_neighbors_at_branch_stations_unchanged`

---

# 1부. 이력 되살리기

### Task 1: GitHub의 지금 이력을 남기고 원래 이력으로 덮어쓰기

사용자가 2026-12-18에 승인했다. 대상은 설계 §4.3 표의 가지 13개뿐이다. develop은 설계 문서 커밋 `26c7c70`까지만 올린다.

- [ ] **Step 1: 지금 값 확인** — `git ls-remote --heads origin`이 가지 13개이고 `main`·`develop`이 `e5c608b`다. 다르면 멈추고 사용자에게 알린다.
- [ ] **Step 2: 남기기** — `git fetch origin '+refs/heads/*:refs/backup/github-2026-12-18/*'`, 이어서 그 13개를 저장소 밖 `../subway_easy-github-2026-12-18.bundle`에 묶고 `git bundle verify`로 확인한다.
- [ ] **Step 3: 덮어쓰기** — 한 번의 `git push --atomic`으로 13개를 올린다. 가지마다 `--force-with-lease=refs/heads/<가지>:<Step 1의 값>`을 붙인다. 성공 기준: 13개 모두 `forced update`, 거절 0개.
- [ ] **Step 4: 확인** — 새로 받은 사본에서 develop의 `Co-Authored-By: Claude` 커밋이 267개(원래 266 + 설계 문서 1)이고, 13개 가지가 설계 표의 커밋과 같다.

되돌리기: `refs/backup/github-2026-12-18/*`를 같은 방법(`--atomic`, 가지마다 lease)으로 다시 올린다.

### Task 2: PR 설명 10개에 표시 넣기와 자동 검사

- [ ] **Step 1:** PR #1~#10의 제목·본문을 받아 저장소 밖에 남긴다.
- [ ] **Step 2:** 본문에 표시 줄이 없는 PR마다 끝에 빈 줄 하나와 표시 줄을 더한다(`gh pr edit <번호> --body-file`). 제목과 나머지 본문은 한 글자도 바꾸지 않는다.
- [ ] **Step 3:** 다시 받아 Step 1과 견준다. 달라진 것은 더한 줄뿐이고, 열린 PR 9개는 그대로 열려 있다.
- [ ] **Step 4:** `gh workflow run server.yml --ref develop`, `gh workflow run android.yml --ref develop` → 둘 다 성공.

---

# 2부. 방향과 신림선

### Task 3: 도착 정보의 방향 바로잡기, 신림선 받기

**Files:**
- Modify: `server/app/services/normalize.py`(`SUBWAY_ID_TO_LINE`, 새 함수), `server/app/services/arrival_service.py`(`_group`의 `key`), `server/scripts/fetch_directions.py`(`collect`)
- Test: `server/tests/unit/test_normalize.py`, `server/tests/unit/test_fetch_directions.py`(새로), `server/tests/integration/test_arrivals_api_quirks.py`

**Interfaces:**
- Produces: `arrival_direction(item: Mapping[str, object]) -> str` — 도착 정보 한 줄의 방향 글자. 없으면 `""`.

- [ ] **Step 1: 실패 테스트**

```python
@pytest.mark.parametrize(("item", "expected"), [
    ({"subwayId": "1065", "updnLine": "하행"}, "상행"),  # 공항철도 서울 방면
    ({"subwayId": "1065", "updnLine": "상행"}, "하행"),
    ({"subwayId": "1002", "updnLine": "외선", "statnId": "1002002111"}, "내선"),  # 용답
    ({"subwayId": "1002", "updnLine": "내선", "statnId": "1002000211", "statnTid": "1002002111"}, "외선"),  # 성수→용답
    ({"subwayId": "1002", "updnLine": "내선", "statnId": "1002000211", "statnTid": "1002000212"}, "내선"),  # 성수 본선
    ({"subwayId": "1002", "updnLine": "내선", "statnId": "1002002341"}, "내선"),  # 까치산지선 도림천
    ({"subwayId": "1063", "updnLine": "상행"}, "상행"),
    ({"subwayId": "1002", "updnLine": "내선", "statnId": None, "statnTid": None}, "내선"),
    ({"subwayId": "1065", "updnLine": None}, ""),
])
def test_arrival_direction(item, expected):
    assert arrival_direction(item) == expected
```

  - `test_fetch_directions.py::test_collect_uses_corrected_directions`: 실제 `data/stations.sqlite`의 `StationIndex`와 용답(1002, 외선, `statnId` 1002002111, "성수행 - 성수방면"), 신림(1094, 상행, "샛강행 - 당곡방면") 행 → `collect`가 `{"stationId": "용답", "line": "2호선", "direction": "내선", "nextId": "성수"}`와 `{"stationId": "신림", "line": "신림선", "direction": "상행", "nextId": "당곡"}`을 준다.
  - `test_arrivals_api_quirks.py::test_sillim_line_trains_are_shown`: 신림 조회에 `item("1094", "상행", "샛강", "신림")` → `trains(body, "신림선", "상행") == ["샛강"]`.
  - `test_arrivals_api_quirks.py::test_airport_line_fills_only_the_missing_side`: 홍대입구에 실시간은 `item("1065", "하행", "서울", "홍대입구")` 하나, 실측에는 휴일 12:00의 상행(서울)·하행(인천공항2터미널) 열차가 하나씩 → 공항철도 그룹이 상행 `realtime`·서울, 하행 `measured`·인천공항2터미널.
  - 지금 잘못된 방향을 기대하는 `test_trains_ending_here_dropped`는 상행 `[]`, 하행 `["인천공항2터미널"]`로 고친다.

- [ ] **Step 2: 실패 확인** — 위 파일들을 돌려 새 테스트가 FAIL.
- [ ] **Step 3: 구현** — 바꾸는 조건은 두 가지뿐이다: `subwayId == "1065"`(상행↔하행), `subwayId == "1002"`이고 `statnId`·`statnFid`·`statnTid` 가운데 하나라도 `"10020021"`로 시작(내선↔외선). 번호표에 `"1094": "신림선"`. `_group`과 `collect`가 `updnLine`을 직접 읽지 않고 이 함수를 쓴다. `position_service.py`와 `ml/parse.py`는 바꾸지 않는다.
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `fix(server): 공항철도·성수지선의 반대 방향을 바로잡고 신림선 실시간을 받는다`

### Task 4: 지선이 시작하는 역의 이전·다음 역

**Files:**
- Modify: `server/app/services/arrival_service.py`(`BRANCH_SKIP` 옆 상수, `_with_neighbors`)
- Test: `server/tests/integration/test_arrivals_api_quirks.py`

**Interfaces:**
- Produces: `BRANCH_STARTS: dict[tuple[str, str], str] = {("성수", "2호선"): "용답", ("신도림", "2호선"): "도림천"}` — 이 역에서 출발하는 지선의 첫 역.

- [ ] **Step 1: 실패 테스트**
  - `test_branch_train_shows_branch_neighbors`: 성수에 "신설동행 - 용답방면"(`statnTid` 1002002111) → 그 그룹의 `nextStation == "용답"`, `prevStation is None`. 신도림에 "까치산행 - 도림천방면" → `"도림천"`, `None`.
  - `test_mainline_neighbors_at_branch_stations_unchanged`: 같은 응답에 섞인 본선 열차는 성수 외선 "뚝섬방면" → 이전 건대입구·다음 뚝섬, 신도림 내선 "문래방면" → 이전 대림·다음 문래.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 그룹의 `towards`가 `BRANCH_STARTS`의 역과 같은 역(`StationIndex.same_station`)이면 다음 역은 그 역, 이전 역은 비운다. 그 밖의 역과 그룹은 지금 코드 그대로다.
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `fix(server): 성수·신도림에서 지선 열차의 다음 역을 지선 쪽 역으로 보인다`

### Task 5: 이웃 역 표 다시 만들기 (열차가 다니는 낮에)

**Files:**
- Modify: `server/scripts/fetch_directions.py`(역 고르기), `server/data/raw/realtime_directions.json`, `server/data/stations.sqlite`
- Test: `server/tests/unit/test_fetch_directions.py`, `server/tests/unit/test_station_index.py`

**Interfaces:**
- Produces: `python -m scripts.fetch_directions [--lines 호선,호선] [역 id ...]` — 주면 그 역만 묻고 그 호선만 모은다. 안 주면 지금처럼 모두. `collect(index, rows_by_api_name, lines: frozenset[str] | None = None)`.

- [ ] **Step 1: 성수 확인** — 성수의 실시간 원본에서 `statnTid`가 1002002111인 줄의 `updnLine`을 본다. **내선**이면 다른 지선 역처럼 반대로 온 것이라 Task 3 그대로 둔다. **외선**이면 성수만 이미 맞는 것이므로, 조건을 `statnId`만 보도록 줄이고 그 테스트 한 줄의 기대값을 `"외선"` 입력 → `"외선"`으로 바꾼다.
- [ ] **Step 2: 실패 테스트**
  - `test_collect_can_be_limited_to_lines`: 신림의 2호선·신림선 행에 `lines=frozenset({"신림선"})` → 신림선 줄만.
  - `test_station_index.py::test_real_neighbors_match_the_timetable_side`(실제 DB): 공항철도 홍대입구 상행 공덕·하행 디지털미디어시티, 2호선 용답 내선 성수·외선 신답, 신설동 내선 용두, 신림선 신림 상행 당곡·하행 서원. 바뀌면 안 되는 것: 2호선 성수 내선 건대입구·외선 뚝섬, 신도림 내선 문래·외선 대림, 도림천 외선 신도림.
- [ ] **Step 3: 모아 둔 자료의 방향 바꾸기** — `realtime_directions.json`에서 공항철도 줄의 상행↔하행(25줄), 2호선 용답·신답·용두·신설동 줄의 내선↔외선(7줄). 다른 줄은 그대로.
- [ ] **Step 4: 모으기** — `--lines 신림선,2호선`과 신림선 11개 역(샛강 대방 서울지방병무청 보라매 보라매공원 보라매병원 당곡 신림 서원 서울대벤처타운 관악산), 성수 용답 신답 용두 신설동. 신도림은 넣지 않는다(도림천이 문래보다 먼저 잡혀 본선의 다음 역이 바뀐다). 키는 `.env`의 `SEOUL_REALTIME_API_KEY`를 읽어 `SEOUL_KEY` 환경 변수로만 넘긴다. 신림선이 20줄(구간 10개 × 두 방향)이 될 때까지 시간을 두고 되풀이한다.
- [ ] **Step 5: DB 다시 만들기** — `python -m scripts.build_stations data/raw/station_master.json data/stations.sqlite data/raw/station_info.json data/raw/realtime_directions.json`. 이전 DB와 견줘 `station_directions`만 달라졌고, 그 차이가 방향이 바뀐 32줄, 신림선 20줄, 성수→용답 1줄뿐인지 본다. (2026-12-18에 지금 자료로 다시 만들어 다섯 표가 모두 같음을 확인했다.)
- [ ] **Step 6: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 7: 커밋** — `fix(data): 이웃 역 표의 공항철도·성수지선 방향을 바로잡고 신림선을 더한다`

### Task 6: 올리기와 배포 확인

- [ ] **Step 1: 고치기 전 응답 남기기** — 배포 서버에서 공항철도 전 역, 2호선 전 역, 신림선 11개 역의 도착 응답(호선·방향·방면·이전 역·다음 역)을 저장소 밖에 남긴다.
- [ ] **Step 2: [승인]** develop을 GitHub에 올린다 → 자동 검사 통과 → 사용자가 Render에서 배포한다.
- [ ] **Step 3: 낮에 확인**
  - 공항철도 전 역·성수지선 5개 역: [지금]의 실시간 열차와, 같은 방향 이름으로 [시각 선택](`/v1/stations/{역}/arrivals?at=` 30분 뒤)에 나온 열차의 행선지가 같은 쪽이고, 이전·다음 역이 실제와 맞는다. 공항철도는 서울 쪽이 상행, 성수지선은 성수 쪽이 내선.
  - 신림선 11개 역: 실시간 열차와 이전·다음 역이 나온다(양 끝 역은 한쪽만).
  - 2호선 본선과 까치산지선: Step 1과 방향·방면 짝이 같다.

되돌리기: 이전 커밋을 다시 배포한다.

---

# 3부. 신분당선

### Task 7: 시험 자료 받기 (VM은 읽기만)

결과는 모두 `server/ml_data/shinbundang-2026-12/`(저장소에 올리지 않음)에 둔다. 나누기와 묶기의 검산한 초안은 그 안의 `plan_drafts/`에 있다.

- [ ] **Step 1:** VM의 `ml_data/collector.sqlite`를 읽기 전용으로 열어 신분당선의 `raw_snapshots`·`events`·`station_map` 줄만 표준 출력으로 받아, 이 컴퓨터에 같은 표 모양의 `raw.sqlite`를 만든다. VM에는 아무 파일도 쓰지 않는다.
- [ ] **Step 2:** 가장 오래된 백업 파일 하나를 이 컴퓨터로 내려받아 여기서 푼다. 신분당선 원본은 `raw.sqlite`에 더하고(겹치는 시각은 한 번만), 푼 DB는 Task 12가 끝날 때까지 둔다.
- [ ] **Step 3: 확인** — 날마다 정상 응답이 2,300줄 이상이고 토요일·일요일이 세 번씩 들어 있다.

### Task 8: 하루 기록을 운행으로 나누기

**Files:**
- Create: `server/ml/passes.py`
- Modify: `server/ml/points.py`(`extract_day`), `server/ml/b1.py`(`main`), `server/ml/b2.py`(`build_b2_by_line`, `main`), `server/ml/position_eval.py`(`main`), `server/ml/evaluate.py`(`main`), `server/ml/analyze.py`(`analyze`)
- Test: `server/tests/unit/test_ml_passes.py`(새로), `server/tests/unit/test_ml_points.py`, `server/tests/ml_helpers.py`(`raw_row`, `add_raw`)

**Interfaces:**
- Produces (`ml/passes.py`):
  - `PASS_LINES: frozenset[str] = frozenset({"신분당선"})`
  - `split_day(events: Iterable[Event], day: date) -> list[Obs]` — 열차 번호 자리에 운행 이름(`14-07`)을 넣은 기록. `events`는 받은 순서대로 준다(시각·역·상태가 같은 기록은 먼저 받은 것을 쓴다).
  - `pass_runs(db_path, line: str, day: date) -> list[Run]` — 그 운행일의 원본에서 만든 운행. 원본이 없으면 `[]`.
  - `raw_rows(db_path, line: str, day: date) -> int` — 그 운행일의 정상 응답 수.
  - `load_runs(db_path, *, line: str | None = None, date_from: date | None = None, date_to: date | None = None) -> list[Run]` — 분석이 쓰는 유일한 입구. `PASS_LINES`는 원본에서, 나머지는 `build_runs(load_events(...))`와 똑같이. `PASS_LINES`의 날짜 목록은 `events`의 운행일에서 얻는다.

- [ ] **Step 1: 실패 테스트** (`test_ml_passes.py`, 역은 A~F, 하행 1, 행선지는 마지막 역)
  - `test_turning_back_starts_a_new_pass`: 14번이 A→D로 갔다가 D→A로 돌아오면 이름이 `14-01`(방향 1), `14-02`(방향 0)이고 각각 네 역.
  - `test_long_gap_starts_a_new_pass`: 같은 방향에서 1,800초 간격은 한 운행, 1,801초는 두 운행.
  - `test_records_after_the_terminal_are_dropped`: D(행선지)에 도착한 뒤 같은 방향으로 찍힌 C 기록은 버리고, 행선지가 아직 D인 D의 출발은 남긴다.
  - `test_destination_is_the_most_frequent_value`: 마지막 기록의 행선지만 A로 바뀌어 와도 운행의 행선지는 D다.
  - `test_empty_early_train_is_removed`: 05:05에 처음 보여 D부터 05:30에 떠나는 운행은 D 이후만 남는다. 05:15:00에 처음 보인 운행은 모두 남는다. 05:25 뒤로 세 역이 안 남으면 통째로 없다.
  - `test_fewer_than_three_stations_is_dropped`, `test_flagged_and_other_days_are_ignored`, `test_input_order_does_not_matter`(시각·역·상태가 겹치지 않는 기록을 섞어 넣어도 같은 운행).
  - `test_run_past_midnight_stays_in_the_day`: 운행일이 그날이고 24:10에 떠나 24:45에 닿는 운행은 그날 운행으로 남고, 시각은 86,400초보다 크다.
  - `test_missing_destination_does_not_break`: 행선지가 모두 `None`이어도 운행이 나오고 `dest_name is None`.
  - `test_load_runs_keeps_other_lines_as_they_are`: 9호선은 `build_runs(load_events(db, line="9호선"))`와 같다. 신분당선은 `events`에 첫 운행만 있어도 원본의 두 운행이 나온다. 원본이 없는 날의 신분당선 운행은 없다.
  - `test_broken_or_failed_responses_are_skipped`: 압축이 깨진 줄, `ERROR-500` 줄이 섞여도 나머지로 만든다.
  - `test_ml_points.py::test_extract_day_keeps_rows_when_raw_is_gone`: 신분당선을 한 번 뽑은 뒤 원본을 지우고 다시 뽑아도 저장한 출발이 그대로다.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 나누는 규칙은 아래 그대로다(2026-12-18에 시험 자료의 운행 4,384번이 똑같이 나뉘는 것을 확인했다). 원본은 `received_at`이 운행일 01:00부터 다음 날 01:00 전이고 `code == "INFO-000"`인 줄을 `parse_rows`로 읽는다.

```python
PASS_GAP_SEC = 1_800
EARLY_FIRST_SEC = 5 * 3600 + 15 * 60  # 이보다 먼저 처음 보인 운행은 빈 차로 나온 것이다
EARLY_KEEP_SEC = 5 * 3600 + 25 * 60  # 그런 운행은 이 뒤의 기록만 남긴다
MIN_PASS_STATIONS = 3


def split_day(events, day):
    start = datetime.combine(day, time(0), tzinfo=KST)
    seen = defaultdict(dict)  # 열차 번호 → (시각, 역, 상태) → 처음 받은 기록
    for e in events:
        if e.service_date == day and e.flag is None:
            seen[e.train_no].setdefault((e.event_at, e.statn_id, e.status), e)
    out = []
    for train_no in sorted(seen):
        number, direction, last, ended = 0, None, None, False
        passes = defaultdict(dict)  # 몇 번째 운행 → (역, 상태) → 가장 이른 기록
        for (at, statn, status), e in sorted(seen[train_no].items(), key=lambda kv: kv[0]):
            if e.direction != direction or (at - last).total_seconds() > PASS_GAP_SEC:
                number, direction, ended = number + 1, e.direction, False
            last = at
            if ended and statn != e.dest_statn_id:
                continue
            ended = ended or (statn == e.dest_statn_id and status == ARRIVE)
            passes[number].setdefault((statn, status), e)
        for number, kept in passes.items():
            out += _observations(start, f"{train_no}-{number:02d}", list(kept.values()))
    return out
```

  `_observations`는 한 운행에 차례로 적용한다: 도착·출발 기록의 가장 이른 시각이 `EARLY_FIRST_SEC` 전이면 `EARLY_KEEP_SEC` 전 기록을 버린다 → 도착이나 출발이 찍힌 역이 `MIN_PASS_STATIONS`보다 적으면 없앤다 → 모든 기록의 행선지를 그 운행에서 가장 많이 나온 값으로 맞춘다.
  위 Files의 읽는 곳들은 모두 `load_runs`를 쓴다. `extract_day`는 `PASS_LINES`이고 `raw_rows == 0`이면 그 날 그 호선을 건드리지 않고 넘어간다.
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `feat(ml): 신분당선 하루 기록을 원본에서 운행으로 나눈다`

### Task 9: 여러 날의 운행을 통째로 묶기

**Files:**
- Create: `server/ml/pass_groups.py`
- Modify: `server/ml/b1.py`(`build_b1_from_points`)
- Test: `server/tests/unit/test_ml_pass_groups.py`(새로), `server/tests/unit/test_ml_b1.py`

**Interfaces:**
- Consumes: `PASS_LINES`(Task 8), `Departure`·`Entry`(`ml/b1.py`).
- Produces:
  - `@dataclass(frozen=True) class PassGroup: base: float; days: tuple[date, ...]; dest_name: str | None; stations: dict[str, int]`
  - `group_passes(points: Sequence[Departure], *, min_days: int, stale_days: int | None, active: Callable[[float], Set[date]] | None = None) -> list[PassGroup]` — 한 요일 구분·한 방향의 출발을 받아 기준 시각 순서로 준다.
  - B1의 새 방식 이름 `"passes"`. `modes`를 주지 않으면 `PASS_LINES`는 늘 이 방식이다. 묶음마다 역별 `Entry` 하나: `train_no`는 묶음 이름(`"000"`부터 시각 순), `n_days`·`first_seen`·`last_seen`은 묶음의 날, `express`는 0.

- [ ] **Step 1: 실패 테스트** (`test_ml_pass_groups.py`)
  - `test_small_daily_shifts_join_into_one_group`: 닷새 동안 +0, +60, −60, +120, +30초로 다니고 운행 이름이 날마다 다른 열차 → 묶음 하나, 역 시각은 중앙값(+30초).
  - `test_more_than_240_seconds_is_another_run`(`stale_days=None`): 사흘 뒤 사흘을 240초 늦추면 묶음 하나, 241초면 둘.
  - `test_one_run_per_day_in_a_group`: 3분 간격 두 열차가 닷새 다니면 묶음 둘.
  - `test_seen_on_less_than_half_of_days_is_dropped`: 여드레 가운데 첫 사흘만 보인 운행은 빠지고, 여섯째 날 처음 나와 사흘 이어진 운행은 남는다(`stale_days=None`).
  - `test_unseen_for_three_days_is_dropped`(`stale_days=3`).
  - `test_days_without_collection_are_not_counted`: 빠진 날이 `active`에 없으면 그 열차는 남고, 있으면 빠진다.
  - `test_station_times_use_the_last_five_days`: 앞 사흘 +0초, 뒤 닷새 +200초 → +200초.
  - `test_station_seen_on_less_than_half_of_the_days_is_left_out`.
  - `test_lonely_last_run_is_dropped`: 22:00~23:20에 10분 간격, 24:27에 한 대 → 24:27은 없다. 운행이 하나뿐이면 남긴다.
  - `test_destination_is_per_group`: 마지막 운행만 행선지가 정자이면 그 묶음만 정자.
  - `test_input_order_does_not_matter`.

  `test_ml_b1.py`: `test_pass_line_uses_groups`(운행 이름이 날마다 달라도 `modes["신분당선"] == "passes"`이고 칸마다 열차 수만큼, 함께 넣은 9호선 칸은 9호선만 넣었을 때와 같다), `test_pass_line_ignores_confirmed_changes`(신분당선 `epochs`를 주어도 칸이 같고 `scopes`에 신분당선이 없다).
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 순서와 값은 아래 그대로다(2026-12-18에 이 모양으로 돌려 설계 §6.5의 운행 수·경로·오차가 나왔다). 같은 값이 겹치면 역 번호, 날짜, 운행 이름 순으로 고른다.
  1. 출발이 3역보다 적은 운행은 뺀다. 기준역은 가장 많이 나온 역, 역마다 평소 차이는 `그 역 − 기준역`의 중앙값, 운행의 기준 시각은 `역 시각 − 평소 차이`의 중앙값.
  2. 하루 운행 수가 중앙값에 가장 가까운 날을 뼈대로 삼고, 나머지 날을 날짜순으로 붙인다.

```python
    for day in sorted(by_day):  # by_day: 날짜 → [(기준 시각, 운행 이름)], groups: [[(기준 시각, 날짜, 이름)]]
        if day == seed:
            continue
        mids = [median(t for t, _, _ in g) for g in groups]
        pairs = sorted(
            (abs(t - m), i, name, t)
            for t, name in by_day[day]
            for i, m in enumerate(mids)
            if abs(t - m) <= SAME_RUN_SEC  # 240
        )
        taken, placed = set(), set()
        for _, i, name, t in pairs:
            if i not in taken and name not in placed:
                groups[i].append((t, day, name))
                taken.add(i)
                placed.add(name)
        groups += [[(t, day, name)] for t, name in sorted(by_day[day]) if name not in placed]
```

  3. 남기는 조건: 보인 날 `>= min_days`, 보인 날 `* 2 >=` 처음 보인 날부터 센 날, 마지막으로 보인 뒤 지난 날 `< stale_days`. 세는 날은 `active(기준 시각)`(없으면 운행이 있는 모든 날)과 보인 날을 합친 것.
  4. 역 시각은 그 역이 보인 최근 5일의 중앙값. 보인 날의 절반이 안 되는 날에만 나온 역은 뺀다. 행선지는 최근 5일에 가장 많은 값.
  5. 앞뒤 묶음이 모두 1,800초보다 멀면 뺀다(묶음이 하나뿐이면 남긴다).

  `build_b1_from_points`는 이 방식의 노선에 `epochs`(재학습 표시 포함)를 쓰지 않고, `active`는 지금처럼 `(요일, 호선, 방향, band_of(기준 시각))`로 찾는다. `pass_groups.py`는 `ml.b1`을 실행 중에 불러오지 않는다(서로 부르게 된다).
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `feat(ml): 신분당선은 여러 날의 운행을 통째로 묶어 시간표를 만든다`

### Task 10: 운행표와 발행

**Files:**
- Modify: `server/ml/trips.py`(`_measured`), `server/ml/publish.py`(`server_b1`, `_run`, `main`)
- Test: `server/tests/unit/test_ml_trips.py`, `server/tests/unit/test_ml_publish.py`, `server/tests/unit/test_measured.py`

**Interfaces:**
- Consumes: B1의 `modes[호선] == "passes"`(Task 9).
- Produces: 이 방식의 운행은 `[None, 0, 행선지, 1, 0, 시각들]`(번호 없음, 실측, 어림 아님). `python -m ml.publish --rebuild`는 요일과 상관없이 B1·B2·운행표를 모두 새로 올린다.

- [ ] **Step 1: 실패 테스트**
  - `test_pass_line_builds_one_trip_per_group`: 신분당선 `modes` `"passes"`, 강남·양재·양재시민의숲에 묶음 둘 → 운행 둘, 번호 `None`, 어림 0, 시각은 칸의 값 그대로.
  - `test_last_train_stops_at_its_own_destination`: 행선지가 정자인 묶음은 정자에서 끝나고 광교까지 이어지지 않는다. 행선지가 광교인 묶음은 광교까지 이어진다.
  - `test_server_b1_hides_group_names`: `"passes"` 노선의 칸은 열차 번호가 모두 `None`이다. `"train_no"` 노선은 그대로다.
  - `test_rebuild_flag_rebuilds_on_any_day`: 화요일에 `--rebuild`를 주면 B1·B2·운행표가 모두 새 이름으로 올라간다. 주지 않으면 지금처럼 운행표만.
  - `test_measured.py::test_unknown_mode_has_no_train_lookup`: `modes`가 `"passes"`인 결과물을 지금 서버 코드가 읽고, `departures`는 나오며 `arrival_at`은 `None`.
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — `"passes"`는 번호로 묶는 길(`numbered`)을 그대로 타되 나가는 번호만 `None`으로 한다.
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `feat(ml): 신분당선 운행표를 묶음에서 만들고 모두 새로 발행하는 선택지를 더한다`

### Task 11: 변경 감지기에서 빼기, 지난 기록 되살리기

**Files:**
- Create: `server/ml/recover_passes.py`
- Modify: `server/ml/changes.py`(`detect_day`), `server/ml/points.py`(`PointStore.keep_only`)
- Test: `server/tests/unit/test_ml_recover_passes.py`(새로), `server/tests/unit/test_ml_changes_state.py`, `server/tests/unit/test_ml_nightly.py`

**Interfaces:**
- Consumes: `PASS_LINES`, `raw_rows`(Task 8), `PointStore.extract_day(db_path, day, *, lines)`.
- Produces:
  - `PointStore.keep_only(line: str, days: Set[date]) -> int` — 그 호선에서 `days` 밖의 출발과 수집 횟수를 지운다. 지운 출발 수.
  - `python -m ml.recover_passes --source <수집 DB> [--source <푼 백업>] [--points …] [--state …] [--day YYYY-MM-DD]`.

- [ ] **Step 1: 실패 테스트**
  - `test_detector_skips_pass_lines`: 시각이 크게 바뀐 신분당선 출발이 있어도 `detect_day`가 신분당선 기록을 만들지 않고, 같은 날 9호선 판단은 그대로다.
  - `test_nightly_enforce_leaves_pass_line_alone`: 상태 파일에 신분당선 확정 기록이 있고 `enforce=True`여도 신분당선 칸이 `enforce=False`일 때와 같다.
  - `test_recover_replaces_only_this_line`: 첫 운행만 든 신분당선 5일과 9호선 5일이 저장된 상태에서, 원본이 뒤 사흘에만 있으면 → 신분당선은 그 사흘만 새 운행으로 남고 앞 이틀은 없어진다. 9호선 출발·수집 횟수는 그대로다.
  - `test_recover_picks_the_fuller_source`: 같은 날이 두 DB에 있으면 정상 응답이 많은 쪽을 쓴다.
  - `test_recover_clears_only_this_lines_judgements`: `records`·`candidates`·`checked`·`delays`에서 신분당선 것만 없어진다.
  - `test_recover_without_raw_changes_nothing`: 원본이 하루도 없으면 종료 코드 2, 두 파일이 그대로.
  - `test_recover_twice_gives_the_same_result`, `test_recover_skips_today`(`--day` 당일은 아직 수집 중이라 넣지 않는다).
- [ ] **Step 2: 실패 확인**
- [ ] **Step 3: 구현** — 노선은 `PASS_LINES`로 고정하고 수집 DB는 읽기 전용으로만 연다. 끝에 되살린 날 수와 범위, 출발 수, 지운 날 수, 지운 판단 수를 한 줄로 찍는다.
- [ ] **Step 4: 통과 확인** — 전체 테스트와 ruff PASS.
- [ ] **Step 5: 커밋** — `feat(ml): 신분당선을 변경 감지에서 빼고 지난 기록을 되살리는 명령을 더한다`

### Task 12: 원본으로 검산

**Files:**
- Create: `docs/ml/2026-12-shinbundang-trips.md`(고치기 전후 수치)

Task 7의 자료와 새 코드만 쓴다. 검산 스크립트는 `server/ml_data/shinbundang-2026-12/`에 둔다.

- [ ] **Step 1: 나누기** — 같은 원본에서 설계 때 스크립트(`vm_sim2.py`의 `day_obs`)와 `split_day`가 만든 운행을 견준다. 다른 것은 첫차 전 규칙, 세 역 규칙, 행선지 규칙으로 설명되는 운행뿐이다.
- [ ] **Step 2: 묶기** — `recover_passes` → `build_b1_from_points` → `build_trips`를 차례로 돌려 설계 §7의 신분당선 기준을 모두 잰다. 운행 수 ±5%, 강남↔판교가 네 시각 모두 환승 없이 13~16분, 평일 하루 빼기에서 두 방향 모두 절반 60초 안·5분 안 88% 이상, 주말(토·일을 합쳐, 운행이 다르면 따로) 하루 빼기에서 실제 열차의 95% 이상이 1분 30초 안, 05:25 전 출발과 홀로 떨어진 막차 없음, 신사·광교 첫차와 정자행 막차가 있음, 역 순서가 뒤집힌 운행 0. 주말은 사흘씩이므로 `min_days=3` 그대로다. 신사 첫 열차는 출발을 못 본 날에 다음 역 출발에서 평소 걸리는 시간을 빼 보는 방법을 견줘 보고, 나아질 때만 쓴다(설계 §9).
- [ ] **Step 3: 다른 노선** — Task 7에서 푼 백업으로, 고치기 전 커밋과 새 코드에서 밤 작업·구간 시간·운행표를 각각 만든다. 신분당선을 뺀 칸·구간·패턴이 모두 같다(만든 시각만 다름).
- [ ] **Step 4:** 기준에 못 미치면 멈추고 원인을 찾는다. 다 맞으면 수치를 문서에 적고 커밋한다 — `docs(ml): 신분당선 운행 되살리기 검산 결과`. 푼 백업을 지운다.

### Task 13: 올리기와 VM 반영

- [ ] **Step 1: [승인]** develop을 GitHub에 올린다 → 자동 검사 통과.
- [ ] **Step 2: [승인]** VM에서 낮에 한다. 먼저 남은 메모리·디스크와 지난밤 작업 네 개의 결과를 보고, `git pull --ff-only`.
- [ ] **Step 3:** `points.sqlite`, `change_state.json`, `artifacts/measured_timetable.json`, `artifacts/segment_times.json`의 사본을 `.before-shinbundang`을 붙여 남긴다.
- [ ] **Step 4:** 가장 오래된 백업을 `ml_data/tmp/`에 풀고 `recover_passes`를 수집 DB와 함께 돌린 뒤, 푼 파일만 지운다. 되살린 날이 20일 이상이고 토·일이 세 번씩이다.
- [ ] **Step 5:** `python -m ml.nightly`를 한 번 돌린다. 신분당선 밖의 칸이 Step 3의 사본과 같다.
- [ ] **Step 6:** `python -m ml.publish --rebuild`. 수집 프로그램은 바뀐 파일을 쓰지 않으므로 다시 켜지 않는다.
- [ ] **Step 7: 배포 서버 확인** — 서버는 6시간마다 새 자료를 확인한다(기다리거나 사용자가 다시 배포한다). 강남→판교·판교→강남·정자→양재가 네 시각 모두 환승 없이 나오고, 신분당선 응답의 열차 번호가 비어 있고, 다른 노선의 경로 다섯 개가 전과 같다. 다음 날 새벽 밤 작업과 발행이 저절로 성공했는지 본다.

되돌리기: Step 3의 사본을 제자리에 두고 VM 코드를 이전 커밋으로 돌린 뒤 `ml.publish`를 다시 돌린다. 수집 DB는 바꾸지 않는다.

### Task 14: 마무리

**Files:**
- Modify: `docs/measurements/seoul-api-known-issues.md`(방향이 반대인 두 노선, 신분당선 번호 재사용), `docs/ml/collector.md`(신분당선은 원본에서 만듦, `recover_passes`·`--rebuild` 쓰는 법), `docs/ml/timetable-changes.md`(§7에 신분당선은 감지에서 뺌), `docs/ml/2026-12-shinbundang-trips.md`(배포 뒤 확인한 값)

- [ ] **Step 1:** 문서를 고치고 커밋한다 — `docs: 세 노선 오류의 원인과 고친 방법을 적는다`
- [ ] **Step 2: [승인]** develop을 올리고 main을 develop으로 맞춘다(되감기 없이 앞으로만).
