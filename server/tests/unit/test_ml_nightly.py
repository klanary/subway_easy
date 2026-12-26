import json
from datetime import datetime, timedelta

import httpx
import pytest
import respx

from app.core.clock import KST
from ml import alerts, nightly
from ml.b0 import RefreshResult, record_refresh
from ml.changes import ChangeState, mark
from ml.nightly import main, run_nightly
from ml.store import Store
from tests.ml_helpers import add_raw as add_api_raw
from tests.ml_helpers import trip, weekdays, write_db
from tests.unit.test_ml_changes_signals import day_events

DAYS = weekdays(8)
LINE = "서해선"  # 공식 시간표가 없어 실측으로 변경을 감지하는 노선
CELL_A = f"1|{LINE}|0|A"
CELL_A9 = "1|7호선|0|A"
H6 = 6 * 3600


def add_raw(db, days, line="7호선", bands=(6, 7), n=120):
    """그 날들의 시간대마다 정상 응답 n건(30초 간격)."""
    store = Store(db)
    for day in days:
        for band in bands:
            at = datetime(day.year, day.month, day.day, tzinfo=KST) + timedelta(hours=band)
            for i in range(n):
                store.add_snapshot(line, at + timedelta(seconds=30 * i), "INFO-000", "{}")
    store.close()


def make_db(tmp_path, shifts, name="c.sqlite", line=LINE):
    """DAYS[i]를 shifts[i]초만큼 밀어 만든 수집 DB."""
    events, days = [], []
    for day, shift in zip(DAYS, shifts, strict=False):
        events += day_events(day, shift=shift, line=line)
        days.append(day)
    db = write_db(tmp_path / name, events)
    add_raw(db, days, line=line)
    return db


@pytest.fixture
def paths(tmp_path):
    return {
        "points_path": tmp_path / "ml_data" / "points.sqlite",
        "state_path": tmp_path / "ml_data" / "change_state.json",
        "out_path": tmp_path / "ml_data" / "artifacts" / "measured_timetable.json",
        "log_path": tmp_path / "ml_data" / "changes.md",
    }


def night(db, paths, n_days, **kw):
    """DAYS[n_days - 1]까지 수집된 다음 날 새벽에 돌린다."""
    return run_nightly(db=db, today=DAYS[n_days - 1] + timedelta(days=1), **paths, **kw)


def artifact(paths):
    return json.loads(paths["out_path"].read_text(encoding="utf-8"))


def a_entry(paths, train_no="9001", cell=CELL_A):
    return {e["train_no"]: e for e in artifact(paths)["cells"][cell]}[train_no]


def statuses(paths):
    return [r.status for r in ChangeState.load(paths["state_path"]).records]


def test_first_run_extracts_all_days_and_writes_artifact(tmp_path, paths, capsys):
    db = make_db(tmp_path, [0] * 5)
    assert night(db, paths, 5) == 0
    art = artifact(paths)
    assert art["version"] == 2 and art["as_of"] == DAYS[4].isoformat()
    assert art["enforce"] is False and art["changes"] == []
    assert a_entry(paths)["secs"] == H6 + 30 and a_entry(paths)["n_days"] == 5
    assert art["stations"]["서해선|A"]["name"] == "A역"
    assert art["window"] == {"1": 20, "2": 8, "3": 8}
    state = ChangeState.load(paths["state_path"])
    assert state.checked == {"서해선|1": DAYS[4]} and state.records == []
    assert not paths["log_path"].exists()
    assert "5일" in capsys.readouterr().out


def test_observe_mode_records_but_does_not_apply_epochs(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180] * 3)
    assert night(db, paths, 8) == 0
    state = ChangeState.load(paths["state_path"])
    assert [(r.status, r.first_date) for r in state.records] == [("confirmed", DAYS[5])]
    art = artifact(paths)
    assert art["enforce"] is False
    assert a_entry(paths)["secs"] == H6 + 30  # 8일의 중앙값은 아직 옛 시각
    assert art["scopes"]["1|서해선|0|6"]["state"] == "changed"
    assert art["changes"][0]["change_date"] == DAYS[5].isoformat()
    log = paths["log_path"].read_text(encoding="utf-8")
    assert "확정" in log and "06시" in log


def test_enforce_applies_epochs(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180] * 3)
    assert night(db, paths, 8, enforce=True) == 0
    entry = a_entry(paths)
    assert (entry["secs"], entry["n_days"]) == (H6 + 180 + 30, 3)
    assert artifact(paths)["enforce"] is True


def test_night_by_night_gives_suspect_then_confirmed(tmp_path, paths):
    six = make_db(tmp_path, [0] * 5 + [180], "six.sqlite")
    assert night(six, paths, 6) == 0
    assert statuses(paths) == ["suspect"]
    assert artifact(paths)["scopes"]["1|서해선|0|6"]["state"] == "suspect"
    eight = make_db(tmp_path, [0] * 5 + [180] * 3, "eight.sqlite")
    assert night(eight, paths, 8) == 0
    assert statuses(paths) == ["confirmed"]


def test_catches_up_missed_days_in_order(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180] * 3)
    assert night(db, paths, 8) == 0
    (record,) = ChangeState.load(paths["state_path"]).records
    assert (record.status, record.first_date, record.decided_date) == (
        "confirmed", DAYS[5], DAYS[7],
    )  # fmt: skip


def test_rerun_same_night_changes_nothing(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180] * 3)
    night(db, paths, 8)
    state_before = paths["state_path"].read_text(encoding="utf-8")
    art_before = artifact(paths)
    log_before = paths["log_path"].read_text(encoding="utf-8")
    assert night(db, paths, 8) == 0
    art_after = artifact(paths)
    art_before.pop("built_at")
    art_after.pop("built_at")
    assert art_after == art_before
    assert paths["state_path"].read_text(encoding="utf-8") == state_before
    assert paths["log_path"].read_text(encoding="utf-8") == log_before


def test_notify_gets_only_confirmed_lines(tmp_path, paths):
    sent: list[str] = []
    six = make_db(tmp_path, [0] * 5 + [180], "six.sqlite")
    night(six, paths, 6, notify=sent.append)
    assert sent == []  # 의심은 기록만
    eight = make_db(tmp_path, [0] * 5 + [180] * 3, "eight.sqlite")
    night(eight, paths, 8, notify=sent.append)
    assert len(sent) == 1 and "확정" in sent[0] and "서해선" in sent[0]


def test_day_without_any_data_is_alerted(tmp_path, paths):
    sent: list[str] = []
    db = make_db(tmp_path, [0] * 5)
    today = DAYS[4] + timedelta(days=2)  # 하루치가 통째로 없다
    assert run_nightly(db=db, today=today, **paths, notify=sent.append) == 0
    assert len(sent) == 1
    assert (today - timedelta(days=1)).isoformat() in sent[0] and "자료가 없습니다" in sent[0]


def test_hours_that_stopped_are_alerted(tmp_path, paths):
    sent: list[str] = []
    db = make_db(tmp_path, [0] * 4)
    # 다섯째 날은 6시대만 모으고 7시대에 멈췄다. 운행은 있으므로 하루가 통째로 빈 것은 아니다.
    other = write_db(tmp_path / "gap.sqlite", [
        e for i in range(5) for e in day_events(DAYS[i], shift=0, line=LINE)
    ])  # fmt: skip
    add_raw(other, DAYS[:4], line=LINE)
    add_raw(other, DAYS[4:5], line=LINE, bands=(6,))
    assert night(db, paths, 4, notify=sent.append) == 0
    assert sent == []  # 고른 날에는 알리지 않는다
    paths["points_path"].unlink()
    assert night(other, paths, 5, notify=sent.append) == 0
    assert len(sent) == 1 and "7시" in sent[0] and "6시" not in sent[0]


def test_one_line_that_stopped_is_alerted_by_name(tmp_path, paths):
    sent: list[str] = []
    events = [e for i in range(5) for e in day_events(DAYS[i], shift=0, line=LINE)]
    events += [e for i in range(4) for e in day_events(DAYS[i], shift=0, line="경강선")]
    db = write_db(tmp_path / "c.sqlite", events)
    add_raw(db, DAYS[:5], line=LINE)
    add_raw(db, DAYS[:4], line="경강선")
    assert night(db, paths, 5, notify=sent.append) == 0
    assert len(sent) == 1 and "경강선" in sent[0] and LINE not in sent[0]


def test_notify_failure_does_not_break_the_run(tmp_path, paths):
    def boom(text: str) -> None:
        raise RuntimeError("웹훅 실패")

    db = make_db(tmp_path, [0] * 5 + [180] * 3)
    assert night(db, paths, 8, notify=boom) == 0


def test_corrupt_state_exits_2_and_keeps_old_artifact(tmp_path, paths, capsys):
    db = make_db(tmp_path, [0] * 5)
    night(db, paths, 5)
    before = paths["out_path"].read_bytes()
    paths["state_path"].write_text("{", encoding="utf-8")
    assert night(db, paths, 5) == 2
    assert paths["out_path"].read_bytes() == before
    assert paths["state_path"].read_text(encoding="utf-8") == "{"
    assert "상태 파일" in capsys.readouterr().err


def test_one_line_failing_keeps_its_previous_cells_and_exits_1(tmp_path, paths, monkeypatch):
    events = []
    for day in DAYS[:5]:
        events += day_events(day, line=LINE)
        events += [o.__class__(**{**vars(o), "line": "5호선"}) for o in day_events(day, line=LINE)]
    db = write_db(tmp_path / "two.sqlite", events)
    assert night(db, paths, 5) == 0
    before = artifact(paths)
    real = nightly.build_b1_from_points

    def flaky(points, **kw):
        if points and points[0].line == "5호선":
            raise RuntimeError("고장")
        return real(points, **kw)

    monkeypatch.setattr(nightly, "build_b1_from_points", flaky)
    assert night(db, paths, 5) == 1
    after = artifact(paths)
    assert after["cells"]["1|5호선|0|A"] == before["cells"]["1|5호선|0|A"]
    assert after["cells"][CELL_A] == before["cells"][CELL_A]
    assert after["modes"]["5호선"] == before["modes"]["5호선"]
    assert (paths["out_path"].parent / "measured_timetable.json.prev").is_file()


def test_no_events_db_exits_2(tmp_path, paths):
    assert run_nightly(db=tmp_path / "없음.sqlite", today=DAYS[0], **paths) == 2
    assert not paths["out_path"].exists()


def test_stale_trains_drop_out_without_detection(tmp_path, paths):
    # 번호 9010이 마지막 사흘 동안 안 다닌다. 감지와 무관하게 시간표에서 빠진다.
    events = []
    for i, day in enumerate(DAYS[:8]):
        events += day_events(day, line=LINE, n=10 if i < 5 else 9)
    db = write_db(tmp_path / "c.sqlite", events)
    add_raw(db, DAYS[:8], line=LINE)
    assert night(db, paths, 8) == 0
    numbers = {e["train_no"] for e in artifact(paths)["cells"][CELL_A]}
    assert "9010" not in numbers and "9009" in numbers


def test_days_without_coverage_keep_trains(tmp_path, paths):
    # 같은 데이터인데 마지막 사흘의 수집 횟수가 모자라면(수집기가 멈춤) 9010을 빼지 않는다.
    events = []
    for i, day in enumerate(DAYS[:8]):
        events += day_events(day, line=LINE, n=10 if i < 5 else 9)
    db = write_db(tmp_path / "c.sqlite", events)
    add_raw(db, DAYS[:5], line=LINE)
    add_raw(db, DAYS[5:8], line=LINE, n=10)
    assert night(db, paths, 8) == 0
    assert "9010" in {e["train_no"] for e in artifact(paths)["cells"][CELL_A]}


def test_main_uses_day_option_and_enforce_flag(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5)
    args = [
        "--db", str(db), "--points", str(paths["points_path"]), "--state", str(paths["state_path"]),
        "--out", str(paths["out_path"]), "--log", str(paths["log_path"]),
        "--day", (DAYS[4] + timedelta(days=1)).isoformat(),
        "--env-file", str(tmp_path / "없음.env"),  # 진짜 server/.env를 읽지 않게
    ]  # fmt: skip
    assert main(args) == 0
    assert artifact(paths)["as_of"] == DAYS[4].isoformat()
    assert main([*args, "--enforce"]) == 0 and artifact(paths)["enforce"] is True


def test_official_fit_is_logged_when_a_timetable_cache_is_given(tmp_path, paths):
    from ml.b0 import B0
    from tests.unit.test_ml_official import CODES, cache_with

    db = make_db(tmp_path, [0] * 3 + [180] * 5, line="7호선")
    state = ChangeState()
    mark(state, [(1, "7호선", 0, 6)], DAYS[3], today=DAYS[3], note="공지")
    state.save(paths["state_path"])
    b0 = B0(cache_with(tmp_path / "tt"), CODES)  # 공식 시간표는 옛 시각 그대로
    assert night(db, paths, 8, b0=b0) == 0
    (record,) = ChangeState.load(paths["state_path"]).records
    assert (record.status, record.official) == ("confirmed", "stale")
    assert "공식 시간표가 아직 옛것" in paths["log_path"].read_text(encoding="utf-8")
    assert artifact(paths)["changes"][0]["official"] == "stale"


def test_missing_timetable_cache_is_skipped(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5)
    args = [
        "--db", str(db), "--points", str(paths["points_path"]), "--state", str(paths["state_path"]),
        "--out", str(paths["out_path"]), "--log", str(paths["log_path"]),
        "--day", (DAYS[4] + timedelta(days=1)).isoformat(),
        "--timetable-cache", str(tmp_path / "없는폴더"),
        "--official-diff", str(tmp_path / "없는파일.json"),
    ]  # fmt: skip
    assert main(args) == 0


def _n_points(paths, day):
    import sqlite3

    con = sqlite3.connect(paths["points_path"])
    try:
        return con.execute(
            "SELECT COUNT(*) FROM departures WHERE service_date = ?", (day.isoformat(),)
        ).fetchone()[0]
    finally:
        con.close()


def test_reextract_replaces_points_for_days_in_the_window(tmp_path, paths):
    import sqlite3

    db = make_db(tmp_path, [0, 0, 0])
    assert night(db, paths, 3) == 0
    full = _n_points(paths, DAYS[1])
    con = sqlite3.connect(paths["points_path"])
    con.execute(
        "DELETE FROM departures WHERE service_date = ? AND train_no ="
        " (SELECT MIN(train_no) FROM departures)",
        (DAYS[1].isoformat(),),
    )
    con.commit()
    con.close()
    checked = ChangeState.load(paths["state_path"]).checked
    assert night(db, paths, 3) == 0
    assert _n_points(paths, DAYS[1]) < full  # 보통 밤에는 이미 뽑은 날을 다시 뽑지 않는다
    assert night(db, paths, 3, reextract=True) == 0
    assert _n_points(paths, DAYS[1]) == full
    assert ChangeState.load(paths["state_path"]).checked == checked


# --- 공식 시간표 후보 ---


def _caches(tmp_path):
    from tests.unit.test_ml_official import CODES, cache_with

    cache_with(tmp_path / "tt-old")
    cache_with(tmp_path / "tt", shift=180)
    return {"timetable_cache": tmp_path / "tt", "codes": CODES}


def _diff(tmp_path, entries):
    diff = tmp_path / "official_diff.json"
    for day, scopes in entries:
        record_refresh(
            diff, RefreshResult(dict.fromkeys(scopes, 1.0), 0, [], "tt-old", {}), today=day
        )
    return diff


def test_official_candidate_confirms_in_one_night_and_is_logged(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    diff = _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])])
    assert night(db, paths, 6, official_diff_path=diff, **_caches(tmp_path)) == 0
    state = ChangeState.load(paths["state_path"])
    (record,) = state.records
    assert (record.status, record.source, record.first_date) == ("confirmed", "official", DAYS[5])
    assert [c.status for c in state.candidates] == ["confirmed"]
    log = paths["log_path"].read_text(encoding="utf-8")
    assert "후보 | 7호선 상행 평일 06시 | 공식 시간표가 달라짐" in log
    assert "확정 | 7호선 상행 평일 06시 | official" in log
    assert a_entry(paths, cell=CELL_A9)["secs"] == H6 + 30  # 관찰 모드: 결과물의 시각은 그대로


def test_catch_up_ingests_every_missed_diff_entry_in_date_order(tmp_path, paths):
    db = make_db(tmp_path, [0] * 3 + [180] * 3, line="7호선")
    diff = _diff(tmp_path, [(DAYS[3], [(1, "7호선", 0, 6)]), (DAYS[5], [(1, "7호선", 0, 7)])])
    assert night(db, paths, 6, official_diff_path=diff, **_caches(tmp_path)) == 0
    first, second = ChangeState.load(paths["state_path"]).candidates
    assert (first.scope[3], first.status) == (6, "confirmed")
    assert [day for day, _ in first.tries] == [DAYS[2], DAYS[3]]  # 옛 시각인 날 → 새 시각인 날
    assert (second.scope[3], second.status) == (7, "open")
    assert [day for day, _ in second.tries] == [DAYS[5]]  # 받은 날의 전날은 일요일이다


def test_without_timetable_cache_candidates_are_ingested_but_not_judged(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    diff = _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])])
    assert night(db, paths, 6, official_diff_path=diff) == 0
    (candidate,) = ChangeState.load(paths["state_path"]).candidates
    assert (candidate.status, candidate.tries) == ("open", [])


def test_rerun_with_candidates_writes_nothing_new(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    diff = _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])])
    kw = {"official_diff_path": diff, **_caches(tmp_path)}
    assert night(db, paths, 6, **kw) == 0
    before = (paths["state_path"].read_text("utf-8"), paths["log_path"].read_text("utf-8"))
    assert night(db, paths, 6, **kw) == 0
    assert (paths["state_path"].read_text("utf-8"), paths["log_path"].read_text("utf-8")) == before


def test_judging_failure_is_reported_and_the_night_still_finishes(tmp_path, paths, monkeypatch):
    def boom(*args, **kw):
        raise RuntimeError("x")

    monkeypatch.setattr(nightly, "judge_candidates", boom)
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    diff = _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])])
    assert night(db, paths, 6, official_diff_path=diff, **_caches(tmp_path)) == 1
    (candidate,) = ChangeState.load(paths["state_path"]).candidates
    assert (candidate.status, candidate.tries) == ("open", [])
    assert artifact(paths)["as_of"] == DAYS[5].isoformat()


def _fill_kw(tmp_path):
    from ml.b0 import B0, TimetableCache
    from tests.unit.test_ml_official import CODES

    kw = _caches(tmp_path)
    return {
        "official_diff_path": _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])]),
        "b0": B0(TimetableCache(tmp_path / "tt"), CODES),
        **kw,
    }


def test_enforce_fills_officially_confirmed_scope_until_two_days_are_observed(tmp_path, paths):
    kw = _fill_kw(tmp_path)
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    assert night(db, paths, 6, enforce=True, **kw) == 0
    cell = artifact(paths)["cells"][CELL_A9]
    assert len(cell) == 10 and all(e["official"] and e["n_days"] == 0 for e in cell)
    assert cell[0]["secs"] == H6 + 180 + 30
    assert artifact(paths)["scopes"]["1|7호선|0|6"]["state"] == "retraining"

    later = make_db(tmp_path, [0] * 5 + [180, 180], name="later.sqlite", line="7호선")
    assert night(later, paths, 7, enforce=True, **kw) == 0
    cell = artifact(paths)["cells"][CELL_A9]
    assert not any(e["official"] for e in cell)
    assert (a_entry(paths, cell=CELL_A9)["secs"], a_entry(paths, cell=CELL_A9)["n_days"]) == (
        H6 + 180 + 30,
        2,
    )


def test_observe_mode_never_fills(tmp_path, paths):
    db = make_db(tmp_path, [0] * 5 + [180], line="7호선")
    assert night(db, paths, 6, **_fill_kw(tmp_path)) == 0
    cells = artifact(paths)["cells"]
    assert not any(e["official"] for cell in cells.values() for e in cell)
    assert a_entry(paths, cell=CELL_A9)["secs"] == H6 + 30


def test_delayed_day_is_not_confirmed_when_observations_still_match_the_old_table(tmp_path, paths):
    # 공식 시간표는 30초 당겨진 것으로 먼저 바뀌었고, 그 날 열차는 옛 시간표대로인데 2분 30초
    # 늦었다(관측은 새 시각보다 옛 시각에 30초 더 가깝다).
    # 후보 판정이 "아직 옛 시간표"라고 보므로 아무것도 확정하지 않는다.
    from tests.unit.test_ml_official import CODES, cache_with

    cache_with(tmp_path / "tt-old")
    cache_with(tmp_path / "tt", shift=-30)
    db = make_db(tmp_path, [0] * 5 + [150], line="7호선")
    diff = _diff(tmp_path, [(DAYS[5], [(1, "7호선", 0, 6)])])
    kw = {"official_diff_path": diff, "timetable_cache": tmp_path / "tt", "codes": CODES}
    assert night(db, paths, 6, **kw) == 0
    state = ChangeState.load(paths["state_path"])
    assert state.records == []
    assert state.candidates[0].tries[-1] == (DAYS[5], "early")


HOOK = "https://discord.com/api/webhooks/1/tok"


def _main_args(db, paths, env):
    return [
        "--db", str(db), "--points", str(paths["points_path"]), "--state", str(paths["state_path"]),
        "--out", str(paths["out_path"]), "--log", str(paths["log_path"]),
        "--day", (DAYS[4] + timedelta(days=1)).isoformat(), "--env-file", str(env),
    ]  # fmt: skip


@respx.mock
def test_main_failure_sends_discord_alert(tmp_path, paths, monkeypatch):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    route = respx.post(HOOK).mock(return_value=httpx.Response(204))
    env = tmp_path / ".env"
    env.write_text(f"DISCORD_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
    assert main(_main_args(tmp_path / "없음.sqlite", paths, env)) == 2
    assert route.call_count == 1
    assert "subway-ml-nightly" in route.calls[0].request.read().decode()


@respx.mock
def test_main_success_sends_nothing_and_alert_error_keeps_exit_code(tmp_path, paths, monkeypatch):
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    route = respx.post(HOOK).mock(return_value=httpx.Response(500))
    env = tmp_path / ".env"
    env.write_text(f"DISCORD_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
    db = make_db(tmp_path, [0] * 5)
    assert main(_main_args(db, paths, env)) == 0
    assert route.call_count == 0
    assert main(_main_args(tmp_path / "없음.sqlite", paths, env)) == 2  # 알림이 500이어도 그대로


def test_main_crash_is_reported_as_failure(tmp_path, paths, monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(alerts, "notifier_from_env", lambda *_: sent.append)

    def boom(**_):
        raise RuntimeError("boom")

    monkeypatch.setattr(nightly, "run_nightly", boom)
    assert main(_main_args(tmp_path / "c.sqlite", paths, tmp_path / ".env")) == 1
    assert len(sent) == 1


def test_nightly_enforce_leaves_pass_line_alone(tmp_path):
    # 감지기를 나중에 적용 모드로 켜도 신분당선 칸은 바뀌지 않아야 한다(설계 2026-12-18 6.4).
    # 확정 기록대로라면 11-11부터 이틀만 남아 3일 규칙에 걸려 칸이 모두 사라진다.
    db = make_db(tmp_path, [0] * 7)
    events = [
        o
        for day in DAYS[:7]
        for i in range(10)
        for o in trip(day, H6 + 360 * i, train_no=str(2001 + i), line="신분당선", direction=1)
    ]
    add_api_raw(write_db(db, events), events)
    cells = {}
    for enforce in (False, True):
        root = tmp_path / ("enforce" if enforce else "observe")
        paths = {
            "points_path": root / "points.sqlite",
            "state_path": root / "change_state.json",
            "out_path": root / "measured_timetable.json",
            "log_path": root / "changes.md",
        }
        state = ChangeState()
        scopes = [(1, "신분당선", 1, band) for band in range(5, 25)]
        mark(state, scopes, DAYS[5], today=DAYS[6], note="시험")
        state.save(paths["state_path"])
        assert night(db, paths, 7, enforce=enforce) == 0
        cells[enforce] = {k: v for k, v in artifact(paths)["cells"].items() if "|신분당선|" in k}
    assert len(cells[False]) == 3 and all(len(v) == 10 for v in cells[False].values())
    assert cells[True] == cells[False]


def test_as_of_is_the_last_day_with_data(tmp_path, paths):
    # 수집이 멈춰도 "어제"라고 적으면 서버의 14일 보호(measured_store.STALE_DAYS)가 움직이지 않는다.
    db = make_db(tmp_path, [0] * 5)
    late = DAYS[4] + timedelta(days=6)
    assert run_nightly(db=db, today=late, **paths) == 0
    assert artifact(paths)["as_of"] == DAYS[4].isoformat()
