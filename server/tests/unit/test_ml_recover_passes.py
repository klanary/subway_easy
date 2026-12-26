"""신분당선 지난 기록 되살리기(설계 2026-12-18 6.6, 한 번 쓰는 명령).

원본이 남은 날은 원본에서 다시 나눈 운행으로 바꾸고, 원본이 없는 날(첫 운행만 담긴 예전 기록)은
지운다. 예전 변경 판단도 지운다. 다른 노선의 기록과 판단은 건드리지 않는다.
"""

import sqlite3

import pytest

from ml.b1 import departure_points
from ml.changes import Candidate, ChangeState, mark
from ml.dataset import build_runs
from ml.points import PointStore
from ml.recover_passes import main
from tests.ml_helpers import add_raw, cover, trip, weekdays, write_db

DAYS = weekdays(5)  # 11-02(월)~11-06(금)
H8 = 8 * 3600
TODAY = "2026-11-09"
NINE = (1, "7호선", 0, 8)
SHIN = (1, "신분당선", 1, 8)


def shin(day, *starts):
    """그 날 신분당선 하행 14번 열차가 starts마다 한 번씩 달린다."""
    return [o for s in starts for o in trip(day, s, train_no="14", line="신분당선", direction=1)]


def source(path, days, *starts):
    """그 날들의 기록과 원본 응답이 든 수집 DB."""
    events = [o for day in days for o in shin(day, *starts)]
    return add_raw(write_db(path, events), events)


@pytest.fixture
def files(tmp_path):
    """예전 방식(첫 운행만, 이름은 열차 번호)으로 저장된 신분당선 5일과 7호선 5일."""
    points = tmp_path / "points.sqlite"
    store = PointStore(points)
    for day in DAYS:
        store.put(departure_points(build_runs(shin(day, H8))))
        store.put(departure_points(build_runs(trip(day, H8, train_no="9001"))))
    cover(store, DAYS)
    cover(store, DAYS, line="신분당선")
    store.close()
    return tmp_path, points, tmp_path / "change_state.json"


def recover(points, state, *sources, day=TODAY):
    args = [a for s in sources for a in ("--source", str(s))]
    return main([*args, "--points", str(points), "--state", str(state), "--day", day])


def stored(points, line, day):
    store = PointStore(points)
    try:
        return store.points(line, 1, [day]), store.coverage(line, day)
    finally:
        store.close()


def names(points, day):
    return {p.train_no for p in stored(points, "신분당선", day)[0]}


def dump(points):
    con = sqlite3.connect(points)
    try:
        return (
            con.execute("SELECT * FROM departures ORDER BY line, service_date, 4, 5, 6").fetchall(),
            con.execute("SELECT * FROM coverage ORDER BY 1, 2, 3").fetchall(),
        )
    finally:
        con.close()


def judged(state_path):
    state = ChangeState()
    mark(state, [SHIN, NINE], DAYS[1], today=DAYS[2], note="시험")
    state.candidates = [
        Candidate(scope=scope, found_on=DAYS[1], old_cache="old", ratio=0.2)
        for scope in (SHIN, NINE)
    ]
    state.checked = {"신분당선|1": DAYS[4], "7호선|1": DAYS[4]}
    state.delays = {"신분당선|1": 30, "7호선|0": 40}
    state.save(state_path)


def test_recover_replaces_only_this_line(files, capsys):
    tmp_path, points, state = files
    nine_before = [stored(points, "7호선", day) for day in DAYS]
    src = source(tmp_path / "c.sqlite", DAYS[2:], H8, H8 + 3600)  # 원본은 뒤 사흘에만 남았다
    src_before = src.read_bytes()
    assert recover(points, state, src) == 0
    for day in DAYS[:2]:
        assert stored(points, "신분당선", day) == ([], None)
    for day in DAYS[2:]:
        assert names(points, day) == {"14-01", "14-02"}  # 원본에서 다시 나눈 운행
        assert set(stored(points, "신분당선", day)[1]) == {8, 9}  # 수집 횟수도 원본에서 다시 센다
    assert [stored(points, "7호선", day) for day in DAYS] == nine_before
    assert src.read_bytes() == src_before  # 수집 DB는 읽기만 한다
    out = capsys.readouterr().out
    assert "되살린 날 3일" in out and "지운 날 2일" in out


@pytest.mark.parametrize("fuller_first", [True, False])
def test_recover_picks_the_fuller_source(files, fuller_first):
    tmp_path, points, state = files
    full = source(tmp_path / "full.sqlite", DAYS, H8, H8 + 3600)
    part = source(tmp_path / "part.sqlite", DAYS, H8)  # 같은 날을 첫 운행 무렵까지만 받은 원본
    assert recover(points, state, *((full, part) if fuller_first else (part, full))) == 0
    assert names(points, DAYS[0]) == {"14-01", "14-02"}


def test_recover_clears_only_this_lines_judgements(files):
    tmp_path, points, state_path = files
    judged(state_path)
    assert recover(points, state_path, source(tmp_path / "c.sqlite", DAYS, H8)) == 0
    after = ChangeState.load(state_path)
    assert [r.scope for r in after.records] == [NINE]
    assert [c.scope for c in after.candidates] == [NINE]
    assert after.checked == {"7호선|1": DAYS[4]} and after.delays == {"7호선|0": 40}


def test_recover_without_raw_changes_nothing(files):
    tmp_path, points, state_path = files
    judged(state_path)
    events = [o for day in DAYS for o in shin(day, H8)]
    src = write_db(tmp_path / "c.sqlite", events)  # 기록만 있고 원본은 이미 지워졌다
    before = points.read_bytes(), state_path.read_bytes()
    assert recover(points, state_path, src) == 2
    assert recover(points, state_path, tmp_path / "none.sqlite") == 2
    assert (points.read_bytes(), state_path.read_bytes()) == before


def test_recover_twice_gives_the_same_result(files):
    tmp_path, points, state_path = files
    judged(state_path)
    src = source(tmp_path / "c.sqlite", DAYS[2:], H8, H8 + 3600)
    assert recover(points, state_path, src) == 0
    first = dump(points), state_path.read_text(encoding="utf-8")
    assert recover(points, state_path, src) == 0
    assert (dump(points), state_path.read_text(encoding="utf-8")) == first


def test_recover_skips_today(files):
    tmp_path, points, state = files
    src = source(tmp_path / "c.sqlite", DAYS[2:], H8, H8 + 3600)
    assert recover(points, state, src, day=DAYS[4].isoformat()) == 0  # 11-06은 아직 수집 중이다
    assert names(points, DAYS[3]) == {"14-01", "14-02"}
    assert stored(points, "신분당선", DAYS[4]) == ([], None)
