"""공식 시간표 다시 받기·차이·관측과의 직접 비교(시간표 변경 계획 Task 6)."""

import re
from datetime import date, timedelta

import httpx
import pytest
import respx

from ml.b0 import (
    B0,
    RETRY_WAITS_SEC,
    UNFETCHED_KEEP_MAX,
    RefreshResult,
    TimetableCache,
    diff_caches,
    load_diff_log,
    main,
    record_refresh,
    refresh,
)
from ml.changes import (
    OFFICIAL_CHANGED_MIN,
    ChangeState,
    load_official_changed,
    mark,
    official_fit,
    render,
)
from ml.points import PointStore
from ml.scopes import scope_key
from tests.ml_helpers import STATIONS, cover, weekdays
from tests.unit.test_ml_changes_signals import day_points

TIMETABLE_URL = re.compile(r"http://openapi\.seoul\.go\.kr:8088/[^/]+/json/SearchSTNTimeTable.*")
DAYS = weekdays(8)
H6 = 6 * 3600
SCOPE = (1, "9호선", 0, 6)
TODAY = date(2026, 11, 23)


def _hms(secs: int) -> str:
    return f"{secs // 3600:02d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


def rows(code: str, *, n=10, gap=360, shift=0, station_index=0) -> list[dict]:
    """06:00부터 gap초 간격 n대가 그 역을 떠나는 시간표."""
    return [
        {
            "TRAIN_NO": str(9001 + i),
            "ARRIVETIME": _hms(H6 + gap * i + 120 * station_index + shift),
            "LEFTTIME": _hms(H6 + gap * i + 120 * station_index + 30 + shift),
            "DESTSTATION": "cd-D",
            "STATION_CD": code,
        }
        for i in range(n)
    ]


def cache_with(directory, **kw) -> TimetableCache:
    cache = TimetableCache(directory)
    for i, station in enumerate(STATIONS[:3]):
        cache.save(f"cd-{station}", 1, 1, rows(f"cd-{station}", station_index=i, **kw))
    return cache


TARGETS = [(f"cd-{s}", 1, 1) for s in STATIONS[:3]]
LINES = {f"cd-{s}": "9호선" for s in STATIONS}
CODES = {("9호선", s): f"cd-{s}" for s in STATIONS}


def test_same_caches_have_no_diff(tmp_path):
    old, new = cache_with(tmp_path / "a"), cache_with(tmp_path / "b")
    assert diff_caches(old, new, TARGETS, LINES) == {}


def test_changed_departure_times_show_up_per_scope(tmp_path):
    old = TimetableCache(tmp_path / "a")
    new = TimetableCache(tmp_path / "b")
    before = rows("cd-A")
    after = [dict(r) for r in before]
    for r in after[:4]:
        r["LEFTTIME"] = _hms(H6 + 3000 + 60 * after.index(r))  # 06:50대로 옮김(같은 시간대)
    old.save("cd-A", 1, 1, before)
    new.save("cd-A", 1, 1, after)
    assert diff_caches(old, new, [("cd-A", 1, 1)], LINES) == {SCOPE: pytest.approx(8 / 14)}


def test_target_missing_from_old_cache_is_skipped(tmp_path):
    old = TimetableCache(tmp_path / "a")
    new = cache_with(tmp_path / "b")
    assert diff_caches(old, new, TARGETS, LINES) == {}


def _reply_with(table: list[dict]) -> httpx.Response:
    body = {
        "SearchSTNTimeTableByIDService": {
            "list_total_count": len(table),
            "RESULT": {"CODE": "INFO-000", "MESSAGE": "정상 처리되었습니다"},
            "row": table,
        }
    }
    return httpx.Response(200, json=body)


@respx.mock
def test_refresh_swaps_directories_and_reports_the_diff(tmp_path):
    cache_dir = tmp_path / "timetable_cache"
    cache_with(cache_dir)

    def reply(request: httpx.Request) -> httpx.Response:
        code = request.url.path.split("/")[-4]
        index = [f"cd-{s}" for s in STATIONS].index(code)
        return _reply_with(rows(code, shift=180, station_index=index))

    respx.get(TIMETABLE_URL).mock(side_effect=reply)
    with httpx.Client() as http:
        result = refresh(
            http, "GENERALKEY", TARGETS, cache_dir, today=TODAY, lines_by_code=LINES,
            sleep=lambda s: None,
        )  # fmt: skip
    assert result.failed == 0 and result.changed[SCOPE] == 1.0
    assert result.old_cache == "timetable_cache-20261123"
    names = sorted(p.name for p in tmp_path.iterdir())
    assert names == ["timetable_cache", "timetable_cache-20261123"]
    assert TimetableCache(cache_dir).rows("cd-A", 1, 1)[0]["LEFTTIME"] == _hms(H6 + 30 + 180)
    old = TimetableCache(tmp_path / "timetable_cache-20261123")
    assert old.rows("cd-A", 1, 1)[0]["LEFTTIME"] == _hms(H6 + 30)


@respx.mock
def test_refresh_keeps_only_recent_old_directories(tmp_path):
    cache_dir = tmp_path / "timetable_cache"
    cache_with(cache_dir)
    (tmp_path / "timetable_cache-20261101").mkdir()
    (tmp_path / "timetable_cache-20261108").mkdir()
    respx.get(TIMETABLE_URL).mock(side_effect=lambda request: _reply_with(rows("x")))
    with httpx.Client() as http:
        refresh(http, "K", TARGETS, cache_dir, today=TODAY, lines_by_code=LINES, keep=1,
                sleep=lambda s: None)  # fmt: skip
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "timetable_cache", "timetable_cache-20261123",
    ]  # fmt: skip


def test_load_official_changed_applies_minimum_and_age(tmp_path):
    path = tmp_path / "official_diff.json"
    assert load_official_changed(path, today=TODAY) == set()
    changed = {SCOPE: 0.10, (1, "9호선", 0, 7): 0.05}
    record_refresh(path, RefreshResult(changed, 0, [], "tt-x", {}), today=TODAY)
    assert OFFICIAL_CHANGED_MIN == 0.10
    assert load_official_changed(path, today=TODAY) == {SCOPE}
    assert load_official_changed(path, today=TODAY + timedelta(days=8)) == {SCOPE}
    assert load_official_changed(path, today=TODAY + timedelta(days=9)) == set()
    path.write_text("{", encoding="utf-8")
    assert load_official_changed(path, today=TODAY) == set()


# --- 빈 역 방어, 옛 캐시 남기기, 차이 목록 ---

NO_DATA = {"RESULT": {"CODE": "INFO-200", "MESSAGE": "해당하는 데이터가 없습니다."}}


def refresh_with(tmp_path, *, n_targets, empty=(), shift=0, **kw) -> RefreshResult:
    """`tmp_path/tt`에 역 n_targets개의 캐시를 두고(없을 때만) 다시 받는다.

    `empty`에 든 역은 "데이터 없음", 나머지는 shift초 민 시간표를 돌려준다.
    """
    cache_dir = tmp_path / "tt"
    codes = [f"cd-{c}" for c in "ABCDEFGHIJ"[:n_targets]]
    if not cache_dir.is_dir():
        cache = TimetableCache(cache_dir)
        for i, code in enumerate(codes):
            cache.save(code, 1, 1, rows(code, station_index=i))

    def reply(request: httpx.Request) -> httpx.Response:
        code = request.url.path.split("/")[-4]
        if code in empty:
            return httpx.Response(200, json=NO_DATA)
        return _reply_with(rows(code, shift=shift, station_index=codes.index(code)))

    with respx.mock:
        respx.get(TIMETABLE_URL).mock(side_effect=reply)
        with httpx.Client() as http:
            return refresh(
                http, "GENERALKEY", [(code, 1, 1) for code in codes], cache_dir,
                today=kw.pop("today", TODAY), lines_by_code=dict.fromkeys(codes, "9호선"),
                sleep=lambda s: None, **kw,
            )  # fmt: skip


def test_station_suddenly_empty_is_kept_and_skipped(tmp_path):
    result = refresh_with(tmp_path, empty={"cd-A"}, n_targets=10)
    assert result.failed == 0 and result.changed == {} and result.old_cache is None
    assert result.skipped == ["cd-A_1_1"] and result.empty_streaks == {"cd-A_1_1": 1}
    assert len(TimetableCache(tmp_path / "tt").rows("cd-A", 1, 1)) == 10


def test_third_empty_reply_in_a_row_is_accepted(tmp_path):
    result = refresh_with(tmp_path, empty={"cd-A"}, n_targets=10, empty_streaks={"cd-A_1_1": 2})
    assert result.skipped == [] and result.empty_streaks == {}
    assert TimetableCache(tmp_path / "tt").rows("cd-A", 1, 1) == []
    assert SCOPE in result.changed


def test_too_many_empty_targets_fail_the_whole_refresh(tmp_path):
    result = refresh_with(tmp_path, empty={"cd-A", "cd-B", "cd-C"}, n_targets=10)  # 30%
    assert result.failed == 3
    assert not list(tmp_path.glob("tt-*"))  # 아무것도 바꾸지 않았다
    assert len(TimetableCache(tmp_path / "tt").rows("cd-A", 1, 1)) == 10


def test_station_that_was_already_empty_is_not_a_skip(tmp_path):
    TimetableCache(tmp_path / "tt").save("cd-A", 1, 1, [])
    for i, code in enumerate(f"cd-{c}" for c in "BCDEFGHIJ"):
        TimetableCache(tmp_path / "tt").save(code, 1, 1, rows(code, station_index=i + 1))
    result = refresh_with(tmp_path, empty={"cd-A"}, n_targets=10)
    assert result.skipped == [] and result.changed == {}


def test_station_fetched_for_the_first_time_is_not_a_change(tmp_path):
    """대상을 넓힌 날과 그다음 날. 처음 받는 역(I)도 처음부터 빈 방향(J)도 조용히 들어온다."""
    cache = TimetableCache(tmp_path / "tt")
    for i, code in enumerate(f"cd-{c}" for c in "ABCDEFGH"):  # 전부터 받던 역
        cache.save(code, 1, 1, rows(code, station_index=i))
    quiet = RefreshResult(changed={}, failed=0, skipped=[], old_cache=None, empty_streaks={})
    for _ in range(2):
        assert refresh_with(tmp_path, empty={"cd-J"}, n_targets=10) == quiet
    assert len(cache.rows("cd-I", 1, 1)) == 10 and cache.rows("cd-J", 1, 1) == []


def test_old_cache_is_kept_only_when_something_changed(tmp_path):
    same = refresh_with(tmp_path, n_targets=10)
    assert same.old_cache is None and not list(tmp_path.glob("tt-*"))
    moved = refresh_with(tmp_path, shift=180, n_targets=10)
    assert moved.old_cache == f"tt-{TODAY:%Y%m%d}" and (tmp_path / moved.old_cache).is_dir()


def test_second_refresh_on_the_same_day_keeps_entry_and_old_cache(tmp_path):
    log = tmp_path / "official_diff.json"
    first = refresh_with(tmp_path, shift=180, n_targets=10)
    record_refresh(log, first, today=TODAY)
    second = refresh_with(tmp_path, shift=180, n_targets=10)  # 이미 새 캐시와 같다
    record_refresh(log, second, today=TODAY)
    (entry,) = load_diff_log(log)["entries"]
    assert entry["old_cache"] == first.old_cache and scope_key(SCOPE) in entry["changed"]
    assert (tmp_path / first.old_cache).is_dir()


def test_second_change_on_the_same_day_keeps_the_first_old_cache(tmp_path):
    refresh_with(tmp_path, shift=180, n_targets=10)
    again = refresh_with(tmp_path, shift=360, n_targets=10)
    assert again.old_cache == f"tt-{TODAY:%Y%m%d}"
    old = TimetableCache(tmp_path / again.old_cache)
    assert old.rows("cd-A", 1, 1)[0]["LEFTTIME"] == _hms(H6 + 30)  # 그날 처음의 옛 시간표


def test_protected_old_caches_survive_pruning(tmp_path):
    for i in range(8):
        (tmp_path / f"tt-2026110{i + 1}").mkdir()
    refresh_with(tmp_path, shift=180, n_targets=10, protected={"tt-20261101"}, keep=2)
    names = sorted(p.name for p in tmp_path.glob("tt-*"))
    assert names == ["tt-20261101", "tt-20261108", "tt-20261123"]  # 보호 1 + 최근 2


def test_diff_log_drops_old_entries_and_reads_legacy_file_as_empty(tmp_path):
    log = tmp_path / "official_diff.json"
    log.write_text('{"checked_on": "2026-11-01", "changed": {}}', encoding="utf-8")  # 옛 꼴
    assert load_diff_log(log)["entries"] == []
    old_day = date(2026, 10, 1)
    record_refresh(log, RefreshResult({SCOPE: 0.5}, 0, [], "tt-20261001", {}), today=old_day)
    record_refresh(log, RefreshResult({}, 0, [], None, {"cd-A_1_1": 1}), today=TODAY)
    data = load_diff_log(log)
    assert [e["checked_on"] for e in data["entries"]] == [TODAY.isoformat()]
    assert data["empty_streaks"] == {"cd-A_1_1": 1} and data["version"] == 2


# --- 실패한 요청 다시 받기, 끝내 못 받은 대상 ---


def refresh_flaky(tmp_path, failures, *, old=None, n=60, empty=(), streaks=None, lines=None):
    """역 n개(평일 상행)를 180초 밀린 새 시간표로 다시 받는다.

    `failures`는 {역 코드: 처음 몇 번 실패하나}. (결과, 요청 수, 쉰 시간들)을 돌려준다.
    """
    codes = [f"s{i:02d}" for i in range(n)]
    cache = TimetableCache(tmp_path / "tt")
    for code in codes if old is None else old:
        cache.save(code, 1, 1, rows(code))
    left, calls, waits = dict(failures), [], []

    def reply(request: httpx.Request) -> httpx.Response:
        code = request.url.path.split("/")[-4]
        calls.append(code)
        if left.get(code, 0) > 0:
            left[code] -= 1
            return httpx.Response(200, text="<html>")  # 실제 실패 모양: 200인데 JSON이 아님
        if code in empty:
            return httpx.Response(200, json=NO_DATA)
        return _reply_with(rows(code, shift=180))

    with respx.mock:
        respx.get(TIMETABLE_URL).mock(side_effect=reply)
        with httpx.Client() as http:
            result = refresh(
                http, "GENERALKEY", [(code, 1, 1) for code in codes], tmp_path / "tt",
                today=TODAY, lines_by_code=lines or dict.fromkeys(codes, "9호선"),
                empty_streaks=streaks, sleep=waits.append,
            )  # fmt: skip
    return result, calls, [w for w in waits if w >= 1]


def first_departure(tmp_path, code: str) -> str:
    return TimetableCache(tmp_path / "tt").rows(code, 1, 1)[0]["LEFTTIME"]


OLD_TIME, NEW_TIME = _hms(H6 + 30), _hms(H6 + 30 + 180)
ALWAYS = 99


def test_failed_request_is_fetched_again_and_the_night_is_saved(tmp_path):
    result, calls, waits = refresh_flaky(tmp_path, {"s03": 1, "s04": 2})
    assert (result.failed, result.unfetched) == (0, [])
    assert {first_departure(tmp_path, c) for c in ("s00", "s03", "s04")} == {NEW_TIME}
    assert calls[60:] == ["s03", "s04", "s04"]  # 실패한 것만 다시 부른다
    assert waits == list(RETRY_WAITS_SEC[:2])


def test_no_waiting_when_nothing_failed(tmp_path):
    _, calls, waits = refresh_flaky(tmp_path, {})
    assert len(calls) == 60 and waits == []


def test_target_that_never_comes_keeps_its_whole_direction_old(tmp_path):
    """한 역만 옛것이면 시간표가 바뀐 날 열차가 그 역을 건너뛴다. 그 방향을 통째로 둔다."""
    lines = {f"s{i:02d}": "9호선" if i < 30 else "8호선" for i in range(60)}
    result, _, waits = refresh_flaky(tmp_path, {"s03": ALWAYS}, lines=lines)
    assert (result.failed, result.unfetched) == (0, ["s03_1_1"])
    assert waits == list(RETRY_WAITS_SEC)
    assert {first_departure(tmp_path, f"s{i:02d}") for i in range(30)} == {OLD_TIME}
    assert {first_departure(tmp_path, f"s{i:02d}") for i in range(30, 60)} == {NEW_TIME}
    assert {scope[1] for scope in result.changed} == {"8호선"}  # 그대로 둔 쪽은 차이가 아니다


def test_too_many_left_after_retries_changes_nothing(tmp_path):
    failures = {f"s{i:02d}": ALWAYS for i in range(UNFETCHED_KEEP_MAX + 1)}
    result, _, _ = refresh_flaky(tmp_path, failures, streaks={"s50_1_1": 1})
    assert (result.changed, result.failed, result.old_cache) == ({}, UNFETCHED_KEEP_MAX + 1, None)
    assert result.empty_streaks == {"s50_1_1": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["tt"]
    assert first_departure(tmp_path, "s00") == first_departure(tmp_path, "s59") == OLD_TIME


def test_broad_outage_is_not_retried(tmp_path):
    result, calls, waits = refresh_flaky(tmp_path, {f"s{i:02d}": 1 for i in range(30)})
    assert result.failed == 30 and len(calls) == 60 and waits == []
    assert [p.name for p in tmp_path.iterdir()] == ["tt"]
    assert first_departure(tmp_path, "s59") == OLD_TIME


def test_unfetched_target_without_old_rows_is_left_out(tmp_path):
    old = [f"s{i:02d}" for i in range(60) if i != 3]  # s03은 처음 받는 역
    result, _, _ = refresh_flaky(tmp_path, {"s03": ALWAYS}, old=old)
    assert (result.failed, result.unfetched) == (0, ["s03_1_1"])
    assert TimetableCache(tmp_path / "tt").rows("s03", 1, 1) is None
    assert first_departure(tmp_path, "s00") == NEW_TIME  # 지킬 지난 행이 없으니 나머지는 새것


def test_empty_streak_survives_a_failed_request_and_a_held_direction(tmp_path):
    streaks = {"s03_1_1": 1, "s04_1_1": 2}
    result, _, _ = refresh_flaky(tmp_path, {"s03": ALWAYS}, empty={"s04"}, streaks=streaks)
    # s03은 답이 없었으니 그대로, s04는 세 번째 빈 답이지만 방향을 통째로 두었으니 다음에 받아들인다
    assert result.empty_streaks == {"s03_1_1": 1, "s04_1_1": 3}
    assert result.skipped == ["s04_1_1"] and first_departure(tmp_path, "s04") == OLD_TIME


def test_whole_line_empty_still_changes_nothing_even_with_a_failure(tmp_path):
    """1호선이 통째로 "데이터 없음"인 밤(2026-12-11, 12-17)."""
    empty = {f"s{i:02d}" for i in range(13)}  # 21%를 넘는다
    result, _, _ = refresh_flaky(tmp_path, {"s00": ALWAYS}, empty=empty | {"s13"})
    assert result.failed == 13 and first_departure(tmp_path, "s59") == OLD_TIME


@pytest.mark.parametrize(("unfetched", "sent"), [([], 0), (["2622_1_1"], 1)])
def test_cli_tells_discord_when_old_rows_were_kept(tmp_path, monkeypatch, unfetched, sent):
    messages: list[str] = []
    monkeypatch.setenv("SEOUL_OPENAPI_KEY", "K")
    monkeypatch.setattr("ml.alerts.notifier_from_env", lambda *_: messages.append)
    result = RefreshResult({}, 0, [], None, {}, unfetched)
    monkeypatch.setattr("ml.b0.refresh", lambda *_a, **_k: result)
    args = ["--refresh", "--diff-out", str(tmp_path / "d.json")]
    assert main(args) == 0
    assert len(messages) == sent and all("2622_1_1" in m for m in messages)


def test_b0_departures_lists_trains_leaving_the_station(tmp_path):
    b0 = B0(cache_with(tmp_path / "tt"), CODES)
    table = b0.departures(1, "9호선", 0, "A")
    assert table[0] == ("9001", H6 + 30) and len(table) == 10
    assert b0.departures(1, "9호선", 1, "A") == []
    assert b0.departures(1, "9호선", 0, "모르는역") == []


@pytest.fixture
def store(tmp_path):
    s = PointStore(tmp_path / "points.sqlite")
    yield s
    s.close()


def _confirmed_state(decided: date) -> ChangeState:
    state = ChangeState()
    mark(state, [SCOPE], decided, today=decided, note="")
    return state


def test_official_fit_marks_stale_when_official_still_has_old_times(tmp_path, store):
    b0 = B0(cache_with(tmp_path / "tt"), CODES)  # 공식은 옛 시각
    state = _confirmed_state(DAYS[0])
    store.put(day_points(DAYS[4], shift=180))  # 관측은 3분 뒤로 바뀐 시각
    cover(store, [DAYS[4]])
    changed = official_fit(b0, store, state, DAYS[4])
    assert [r.official for r in changed] == ["stale"]
    assert render(changed)[0].endswith("공식 시간표가 아직 옛것")
    assert official_fit(b0, store, state, DAYS[4]) == []  # 달라진 것이 없으면 다시 알리지 않는다


def test_official_fit_marks_fits_when_official_matches(tmp_path, store):
    b0 = B0(cache_with(tmp_path / "tt", shift=180), CODES)
    state = _confirmed_state(DAYS[0])
    store.put(day_points(DAYS[4], shift=180))
    changed = official_fit(b0, store, state, DAYS[4])
    assert [r.official for r in changed] == ["fits"]


def test_official_fit_waits_three_days_and_skips_lines_without_timetable(tmp_path, store):
    b0 = B0(cache_with(tmp_path / "tt"), CODES)
    state = _confirmed_state(DAYS[3])
    store.put(day_points(DAYS[4], shift=180))
    assert official_fit(b0, store, state, DAYS[4]) == []  # 확정 하루 뒤
    other = ChangeState()
    mark(other, [(1, "경의중앙선", 0, 6)], DAYS[0], today=DAYS[0], note="")
    assert official_fit(b0, store, other, DAYS[4]) == []


def test_cli_refresh_needs_the_general_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SEOUL_OPENAPI_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("SEOUL_POSITION_API_KEY=POS\n", encoding="utf-8")
    assert main(["--refresh", "--env-file", str(env)]) == 2


def test_targets_cover_lines_1_to_9_and_all_three_day_types():
    from ml.b0 import TIMETABLE_LINES, targets_for

    codes = {("1호선", "s1"): "0150", ("9호선", "s9"): "4101", ("경의중앙선", "k"): "1219"}
    targets = targets_for(codes, set(TIMETABLE_LINES))
    assert "1호선" in TIMETABLE_LINES and len(TIMETABLE_LINES) == 9
    assert targets == sorted(
        (code, day_type, inout)
        for code in ("0150", "4101")
        for day_type in (1, 2, 3)
        for inout in (1, 2)
    )
