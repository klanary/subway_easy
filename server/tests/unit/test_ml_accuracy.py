"""어제 안내한 도착을 실제와 견주기(ml/accuracy.py)."""

import json
from datetime import timedelta

from app.services.trips import TripsData
from ml.accuracy import KEEP_DAYS, load_history, save_history, score_days, score_line
from ml.dataset import build_runs
from tests.ml_helpers import MON, trip, write_db

STOPS = ("A", "B", "C", "D")
IDS = {s: f"S-{s}" for s in STOPS}
FULL = {band: 120 for band in range(0, 30)}  # 시간마다 30초 간격으로 다 받았다
EVERY = range(6 * 3600, 23 * 3600 + 1, 600)  # 10분마다 한 대


def timetable(starts=EVERY, line="9호선", built_on=MON) -> dict:
    """A→D를 120초 간격으로 달리고 역마다 30초 서는 운행표."""
    rows = [
        [str(i), 0, "S-D", 0, 0, [t for k in range(4) for t in (s + 120 * k, s + 120 * k + 30)]]
        for i, s in enumerate(starts)
    ]
    pattern = {"line": line, "direction": "상행", "stops": [0, 1, 2, 3], "trips": rows}
    return {
        "kind": "trips-server", "version": 1, "built_on": built_on.isoformat(),
        "stations": [IDS[s] for s in STOPS], "day_types": {"1": [pattern]},
    }  # fmt: skip


def observed(late=0, starts=EVERY, skip=(), line="9호선", day=MON):
    out = []
    for i, s in enumerate(starts):
        out += [
            o
            for o in trip(day, s + late, train_no=str(i), line=line, stations=STOPS)
            if (i, o.statn_id) not in skip
        ]
    return out


def score(obs, *, trips=None, bands=FULL):
    day = TripsData.from_artifact(trips or timetable()).day(1)
    return score_line(build_runs(obs), IDS, day, "9호선", bands)


def test_trains_on_time_are_all_within_a_minute():
    got = score(observed())
    assert got["n"] > 0 and got["unknown"] == 0
    assert got["within60"] == got["within180"] == got["n"] and got["late300"] == 0


def test_late_trains_fall_into_the_wider_bucket():
    got = score(observed(late=100))
    assert got["within60"] == 0 and got["within180"] == got["n"] and got["late300"] == 0


def test_catching_an_earlier_train_is_not_late():
    # 운행표가 모르는 열차가 있어 안내보다 일찍 닿는다. 안내와 다르지만 늦은 것은 아니다.
    planned = [s for s in EVERY if not 9 * 3600 <= s < 10 * 3600]
    got = score(observed(), trips=timetable(planned))
    assert got["within180"] < got["n"] and got["late300"] == 0


def test_train_that_never_ran_counts_as_wrong():
    # 9시부터 한 시간 동안 열차가 없었다. 그때 물은 사람에게 안내한 도착은 틀렸다.
    running = [s for s in EVERY if not 9 * 3600 <= s < 10 * 3600]
    got = score(observed(starts=running))
    assert got["late300"] > 0 and got["unknown"] == 0


def test_arrival_the_collector_missed_is_unknown_not_wrong():
    # 30번 열차가 C에, 40번 열차가 B에 선 기록만 없다. 앞뒤 역에는 찍혔으니 다니기는 했다.
    everything = score(observed())
    got = score(observed(skip={(30, "C"), (40, "B")}))
    assert got["unknown"] == 2 and got["within60"] == got["n"]
    assert got["n"] + got["unknown"] == everything["n"]


def test_hours_with_broken_collection_are_not_scored():
    bands = {band: n for band, n in FULL.items() if band != 9}
    running = [s for s in EVERY if not 9 * 3600 <= s < 10 * 3600]
    got = score(observed(starts=running), bands=bands)
    assert got["within60"] == got["n"] and got["unknown"] > 0


def test_line_without_observations_is_not_scored():
    assert score([]) is None


def run_days(tmp_path, history, today, trips=None, days=1):
    db = tmp_path / "collector.sqlite"
    obs = [o for d in range(days) for o in observed(day=MON + timedelta(days=d))]
    write_db(db, obs)
    return score_days(db, trips or timetable(), history, today=today, coverage=lambda *_: FULL)


def test_scores_only_days_the_published_timetable_was_used(tmp_path):
    # 월요일 새벽에 올린 운행표로 월·화를 안내했다(화요일 새벽에는 올리지 못했다).
    got = run_days(tmp_path, [], MON + timedelta(days=2), days=2)
    assert [d["date"] for d in got] == ["2026-11-02", "2026-11-03"]
    assert {d["built_on"] for d in got} == {"2026-11-02"}
    assert got[0]["lines"]["9호선"]["within60"] > 0


def test_timetable_published_today_scores_nothing(tmp_path):
    assert run_days(tmp_path, [], MON) == []


def test_scoring_twice_changes_nothing(tmp_path):
    once = run_days(tmp_path, [], MON + timedelta(days=1))
    assert run_days(tmp_path, once, MON + timedelta(days=1)) == once


def test_history_keeps_recent_days_only(tmp_path):
    old = [
        {"date": (MON - timedelta(days=n)).isoformat(), "built_on": "", "lines": {}}
        for n in range(KEEP_DAYS + 5, 0, -1)
    ]
    got = run_days(tmp_path, old, MON + timedelta(days=1))
    assert len(got) == KEEP_DAYS and got[-1]["date"] == MON.isoformat()


def test_history_file_round_trip(tmp_path):
    path = tmp_path / "accuracy.json"
    assert load_history(path) == []
    days = [{"date": "2026-11-02", "built_on": "2026-11-02", "lines": {}}]
    save_history(path, days)
    assert load_history(path) == days
    assert json.loads(path.read_text(encoding="utf-8"))["kind"] == "accuracy"
