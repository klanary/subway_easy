import json
from datetime import date, timedelta

import pytest

from ml.b1 import departure_points
from ml.changes import (
    ChangeState,
    CorruptState,
    annotate,
    append_log,
    clear,
    detect_day,
    main,
    mark,
    render,
)
from ml.dataset import build_runs
from ml.points import PointStore
from tests.ml_helpers import cover, trip, weekdays
from tests.unit.test_ml_changes_signals import H6, day_points

DAYS = weekdays(12)  # 11-02(월)부터 평일 12일. DAYS[9]는 금요일(11-13), DAYS[10]은 월요일(11-16)
LINE = "서해선"
SCOPE = (1, LINE, 0, 6)


@pytest.fixture
def store(tmp_path):
    s = PointStore(tmp_path / "points.sqlite")
    yield s
    s.close()


def points(day, **kw):
    """공식 시간표가 없는 노선의 하루치(1~9호선은 실측으로 감지하지 않는다)."""
    return day_points(day, **{"line": LINE, **kw})


def put(store, day, **kw):
    store.put(points(day, **kw))
    cover(store, [day], line=kw.get("line", LINE))


def base(store, n=5):
    for day in DAYS[:n]:
        put(store, day)


def run(store, state, upto, **kw):
    """DAYS[0..upto]를 날짜순으로 판단하고, 마지막 날에 바뀐 기록을 돌려준다."""
    changed = []
    for day in DAYS[: upto + 1]:
        changed = detect_day(store, state, day, **kw)
    return changed


def only(state, status=None):
    records = [r for r in state.records if status is None or r.status == status]
    assert len(records) == 1, [(r.scope, r.status) for r in state.records]
    return records[0]


def test_normal_days_leave_no_records(store):
    base(store, 7)
    state = ChangeState()
    assert run(store, state, 6) == []
    assert state.records == [] and state.epochs() == {}
    assert state.checked == {"서해선|1": DAYS[6]}


def test_three_lasting_days_confirm_with_first_day_as_change_date(store):
    base(store)
    for day in DAYS[5:8]:
        put(store, day, shift=180)
    state = ChangeState()
    first = run(store, state, 5)
    assert [(r.scope, r.status) for r in first] == [(SCOPE, "suspect")]
    assert first[0].triggers == ("shifted", "moved") and first[0].kind == "retime"
    assert detect_day(store, state, DAYS[6]) == []  # 이틀이 똑같아도 아직 의심이다
    assert only(state).status == "suspect" and state.epochs() == {}
    third = detect_day(store, state, DAYS[7])
    record = only(state)
    assert third == [record]
    assert (record.status, record.first_date, record.decided_date) == (
        "confirmed", DAYS[5], DAYS[7],
    )  # fmt: skip
    assert record.days == DAYS[5:8] and record.source == "measured"
    assert state.epochs() == {SCOPE: DAYS[5]}


def test_one_bad_day_then_normal_is_cleared(store):
    base(store)
    put(store, DAYS[5], shift=180)
    put(store, DAYS[6])
    state = ChangeState()
    run(store, state, 6)
    record = only(state)
    assert (record.status, record.note) == ("cleared", "하루짜리")
    assert state.epochs() == {}
    assert state.incidents() == {SCOPE: {DAYS[5]}}


def test_three_days_with_different_late_trains_do_not_confirm(store):
    # 사흘 내리 의심이지만 늦은 열차가 날마다 다르다. 열차마다 사흘의 중앙값은 평소 시각이다.
    base(store)
    for i in range(3):
        put(store, DAYS[5 + i], shift=180, late=range(3 * i, 3 * i + 3))
    put(store, DAYS[8])
    state = ChangeState()
    run(store, state, 7)
    record = only(state)
    assert record.status == "suspect" and record.days == DAYS[5:8]
    detect_day(store, state, DAYS[8])
    assert (only(state).status, only(state).note) == ("cleared", "3일")
    assert state.epochs() == {}


def test_going_back_to_the_usual_times_is_not_another_change(store):
    # 여러 날 똑같이 늦어 확정된 뒤 평소로 돌아왔다. 최근 창의 시간표와 같으므로 변경이 아니다.
    base(store)
    for i, day in enumerate(DAYS[5:11]):
        put(store, day, shift=180 if i < 3 else 0)
    state = ChangeState()
    run(store, state, 10)
    assert [r.first_date for r in state.records if r.status == "confirmed"] == [DAYS[5]]


def test_scattered_delays_after_a_change_are_not_another_change(store):
    # 시간표가 3분 밀린 뒤, 날마다 다른 열차가 3분씩 더 늦는다. 옛 시간표와는 다르지만
    # 바뀐 시간표와는 같으므로 다시 확정하지 않는다.
    base(store)
    for day in DAYS[5:8]:
        put(store, day, shift=180)
    for i, day in enumerate(DAYS[8:11]):
        put(store, day, start=H6 + 180, shift=180, late=range(3 * i, 3 * i + 3))
    state = ChangeState()
    run(store, state, 10)
    assert [r.first_date for r in state.records if r.status == "confirmed"] == [DAYS[5]]
    assert state.open_suspect(SCOPE).days == DAYS[8:11]


def test_uncovered_day_does_not_count_toward_the_three_days(store):
    base(store)
    put(store, DAYS[5], shift=180)
    store.put(points(DAYS[6], shift=180))
    store.set_coverage(LINE, DAYS[6], {6: 10})
    put(store, DAYS[7], shift=180)
    put(store, DAYS[8], shift=180)
    state = ChangeState()
    run(store, state, 7)
    assert only(state).status == "suspect"
    detect_day(store, state, DAYS[8])
    assert only(state).status == "confirmed"
    assert only(state).days == [DAYS[5], DAYS[7], DAYS[8]]


def test_lines_with_an_official_timetable_are_not_detected(store):
    # 1~9호선은 공식 시간표를 쓰고, 그 변경은 후보 판정(ml.official)이 본다.
    for i, day in enumerate(DAYS[:8]):
        put(store, day, line="9호선", shift=180 if i >= 5 else 0)
    state = ChangeState()
    run(store, state, 7)
    assert state.records == [] and state.checked == {}


def test_open_suspects_of_official_lines_are_closed(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    run(store, state, 5)
    old = only(state)
    old.scope = (1, "9호선", 0, 6)  # 예전 규칙이 남긴 의심
    mark(state, [(1, "9호선", 0, 7)], DAYS[4], today=DAYS[5], note="공지")
    put(store, DAYS[6], line="9호선")
    assert detect_day(store, state, DAYS[6]) == [old]
    assert (old.status, old.decided_date, old.note) == ("cleared", DAYS[6], "실측으로 보지 않음")
    assert state.epochs() == {(1, "9호선", 0, 7): DAYS[4]}  # 확정은 건드리지 않는다


def test_renumber_confirms_as_renumber(store):
    base(store)
    for day in DAYS[5:8]:
        put(store, day, first_no=8001)
    state = ChangeState()
    run(store, state, 7)
    record = only(state)
    assert (record.status, record.kind, record.triggers) == ("confirmed", "renumber", ("numbers",))


def test_uncovered_band_is_neither_suspected_nor_cleared(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    run(store, state, 5)
    # 수집이 빈 날: 열차가 절반만 보이지만 판단하지 않는다.
    store.put(points(DAYS[6], n=5))
    store.set_coverage("서해선", DAYS[6], {6: 10})
    assert detect_day(store, state, DAYS[6]) == []
    record = only(state)
    assert record.status == "suspect" and record.missed == [DAYS[6]]
    # 수집 횟수를 모르는 날도 같다.
    for day in DAYS[7:9]:
        store.put(points(day, n=5))
        assert detect_day(store, state, day) == []
    assert only(state).status == "suspect"
    store.put(points(DAYS[9], n=5))
    gave_up = detect_day(store, state, DAYS[9])
    assert [(r.status, r.note) for r in gave_up] == [("cleared", "확인 못 함")]


def test_uncovered_day_creates_no_new_suspect(store):
    base(store)
    store.put(points(DAYS[5], n=5))  # coverage 없음
    state = ChangeState()
    assert run(store, state, 5) == [] and state.records == []


def test_weekend_days_between_do_not_interrupt(store):
    base(store, 9)
    put(store, DAYS[9], shift=180)  # 금요일
    saturday, sunday = DAYS[9] + timedelta(days=1), DAYS[9] + timedelta(days=2)
    put(store, saturday)
    put(store, sunday)
    put(store, DAYS[10], shift=180)  # 월요일
    put(store, DAYS[11], shift=180)
    state = ChangeState()
    run(store, state, 9)
    assert detect_day(store, state, saturday) == []
    assert detect_day(store, state, sunday) == []
    assert only(state).status == "suspect"
    detect_day(store, state, DAYS[10])
    detect_day(store, state, DAYS[11])
    assert only(state).status == "confirmed"


def test_after_confirm_next_day_is_quiet(store):
    base(store)
    for day in DAYS[5:9]:
        put(store, day, shift=180)
    state = ChangeState()
    run(store, state, 7)
    assert detect_day(store, state, DAYS[8]) == []
    assert len(state.records) == 1


def test_detect_day_twice_is_idempotent(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    run(store, state, 5)
    before = state.to_json()
    assert detect_day(store, state, DAYS[5]) == []
    assert detect_day(store, state, DAYS[3]) == []
    assert state.to_json() == before


def test_state_roundtrip_and_atomic_save(store, tmp_path):
    base(store)
    for day in DAYS[5:8]:
        put(store, day, shift=180)
    state = ChangeState()
    run(store, state, 7)
    path = tmp_path / "state" / "change_state.json"
    state.save(path)
    loaded = ChangeState.load(path)
    assert loaded.to_json() == state.to_json()
    assert loaded.epochs() == {SCOPE: DAYS[5]} and loaded.checked == state.checked
    state.save(path)
    assert sorted(p.name for p in path.parent.iterdir()) == [
        "change_state.json", "change_state.json.prev",
    ]  # fmt: skip


def test_corrupt_state_raises_and_file_is_untouched(tmp_path):
    path = tmp_path / "change_state.json"
    path.write_text('{"records": [{"scope": ', encoding="utf-8")
    with pytest.raises(CorruptState):
        ChangeState.load(path)
    path.write_text('{"records": "아님"}', encoding="utf-8")
    with pytest.raises(CorruptState):
        ChangeState.load(path)
    assert path.read_text(encoding="utf-8") == '{"records": "아님"}'


def test_missing_state_is_empty(tmp_path):
    state = ChangeState.load(tmp_path / "없음.json")
    assert state.records == [] and state.checked == {}


def test_mark_then_clear_restores_window():
    state = ChangeState()
    scopes = [(1, "서해선", 1, band) for band in (5, 6, 7)]
    made = mark(state, scopes, DAYS[5], today=DAYS[6], note="기사: 급행 증편")
    assert [(r.status, r.source, r.first_date) for r in made] == [
        ("confirmed", "manual", DAYS[5])
    ] * 3
    assert state.epochs() == dict.fromkeys(scopes, DAYS[5])
    cleared = clear(state, scopes[:2], today=DAYS[7], note="잘못 봄")
    assert [r.status for r in cleared] == ["cleared", "cleared"]
    assert state.epochs() == {scopes[2]: DAYS[5]}


def test_mark_replaces_an_open_suspect(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    run(store, state, 5)
    mark(state, [SCOPE], DAYS[5], today=DAYS[5], note="공지")
    assert state.open_suspect(SCOPE) is None
    assert state.epochs() == {SCOPE: DAYS[5]}


def test_render_merges_adjacent_bands():
    state = ChangeState()
    made = mark(
        state,
        [(1, "서해선", 1, band) for band in (5, 6, 7)] + [(1, "서해선", 1, 10)],
        date(2026, 11, 20),
        today=date(2026, 11, 23),
        note="",
    )
    lines = render(made)
    assert len(lines) == 2
    assert lines[0].startswith("- 2026-11-23 확정 | 서해선 하행 평일 05~07시 |")
    assert "2026-11-20부터" in lines[0] and lines[0].endswith("manual")
    assert "10시" in lines[1]
    assert render([]) == []


def test_render_shows_signals_and_direction_names(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    (record,) = run(store, state, 5)
    (line,) = render([record], direction_names={("서해선", 0): "개화 방면"})
    assert "의심" in line and "서해선 개화 방면 평일 06시" in line
    assert "어긋남 100%" in line and "retime" in line


def test_append_log_adds_dated_sections(tmp_path):
    path = tmp_path / "ml_data" / "changes.md"
    append_log(path, DAYS[5], [])
    assert not path.exists()
    append_log(path, DAYS[5], ["- 줄 하나"])
    append_log(path, DAYS[6], ["- 줄 둘", "- 줄 셋"])
    text = path.read_text(encoding="utf-8")
    assert text.count("## ") == 2 and f"## {DAYS[6].isoformat()}" in text
    assert text.index("줄 하나") < text.index("줄 둘")


def test_annotate_adds_scopes_and_changes(store):
    base(store)
    for day in DAYS[5:8]:
        put(store, day, shift=180)
    put(store, DAYS[7], shift=180, start=10 * 3600, first_no=7001)
    state = ChangeState()
    run(store, state, 7)
    mark(state, [(1, "서해선", 1, 8)], DAYS[7], today=DAYS[7], note="공지")
    artifact = {"scopes": {"1|서해선|1|8": {"state": "retraining", "since": DAYS[7].isoformat()}}}
    out = annotate(artifact, state, as_of=DAYS[7], enforce=False)
    assert out["enforce"] is False
    assert out["scopes"]["1|서해선|0|6"]["state"] == "changed"
    assert out["scopes"]["1|서해선|1|8"]["state"] == "retraining"  # 이미 적힌 것은 그대로
    assert out["scopes"]["1|서해선|1|8"]["kind"] == "manual"
    kinds = {(c["direction"], c["band_from"], c["band_to"], c["source"]) for c in out["changes"]}
    assert kinds == {(0, 6, 6, "measured"), (1, 8, 8, "manual")}
    later = annotate({"scopes": {}}, state, as_of=DAYS[7] + timedelta(days=15), enforce=True)
    assert later["scopes"] == {} and len(later["changes"]) == 2  # 14일이 지나면 표시는 빠진다


def test_annotate_marks_open_suspects(store):
    base(store)
    put(store, DAYS[5], shift=180)
    state = ChangeState()
    run(store, state, 5)
    out = annotate({"scopes": {}}, state, as_of=DAYS[5], enforce=False)
    assert out["scopes"]["1|서해선|0|6"]["state"] == "suspect" and out["changes"] == []


def test_cli_mark_show_clear(tmp_path, capsys):
    state_path = tmp_path / "change_state.json"
    log_path = tmp_path / "changes.md"
    common = ["--state", str(state_path), "--log", str(log_path)]
    code = main(
        ["mark", *common, "--line", "서해선", "--direction", "1", "--day-type", "1",
         "--from", "5", "--to", "7", "--date", "2026-11-20", "--note", "기사"]
    )  # fmt: skip
    assert code == 0
    state = ChangeState.load(state_path)
    assert len(state.epochs()) == 3
    assert "05~07시" in log_path.read_text(encoding="utf-8")
    assert main(["show", "--state", str(state_path)]) == 0
    assert "서해선" in capsys.readouterr().out
    code = main(
        ["clear", *common, "--line", "서해선", "--direction", "1", "--day-type", "1",
         "--from", "5", "--to", "7", "--note", "되돌림"]
    )  # fmt: skip
    assert code == 0 and ChangeState.load(state_path).epochs() == {}


def test_cli_with_corrupt_state_exits_2(tmp_path):
    state_path = tmp_path / "change_state.json"
    state_path.write_text("{", encoding="utf-8")
    assert main(["show", "--state", str(state_path)]) == 2
    assert state_path.read_text(encoding="utf-8") == "{"
    assert json.loads("{}") == {}


def pass_points(day, shift=0):
    """그 날 06:00부터 6분 간격 신분당선 상행 10대. 운행 이름은 날마다 다르다."""
    events = [
        o
        for i in range(10)
        for o in trip(day, H6 + 360 * i + shift, train_no=f"{day.day}-{i:02d}", line="신분당선")
    ]
    return departure_points(build_runs(events))


def test_detector_skips_pass_lines(store):
    # 신분당선은 날마다 1~3분씩 달리 다녀 변경과 평소 흔들림을 가르기 어렵다.
    # 변경은 여러 날을 묶는 방식이 스스로 따라간다(설계 2026-12-18 6.4).
    for i, day in enumerate(DAYS[:8]):
        shift = 180 if i >= 5 else 0
        put(store, day, shift=shift)
        store.put(pass_points(day, shift=shift))
        cover(store, [day], line="신분당선")
    state = ChangeState()
    run(store, state, 7)
    assert [(r.scope, r.status) for r in state.records] == [(SCOPE, "confirmed")]
    assert set(state.checked) == {"서해선|1"}
