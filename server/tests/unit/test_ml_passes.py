"""신분당선: 하루 위치 기록을 운행으로 나누기(`ml/passes.py`).

신분당선은 같은 열차 번호가 하루에 여러 번 오간다. 이벤트 표는 (열차 번호, 역, 상태)마다
한 줄만 남겨 두 번째 운행부터 사라지므로, 원본 응답을 운행으로 나눠 쓴다.
"""

import random
import sqlite3
import zlib
from dataclasses import replace
from datetime import datetime, timedelta

from app.core.clock import KST
from ml.dataset import ARRIVE, DEPART, ENTER, build_runs, load_events
from ml.passes import load_runs, pass_runs, raw_rows, split_day
from ml.store import Store, iso
from tests.ml_helpers import MON, add_raw, timetable, to_event, trip, weekdays, write_db

LINE = "신분당선"
DAY = MON
H6 = 6 * 3600
H8 = 8 * 3600
ABCD = ("A", "B", "C", "D")
ABCDEF = ("A", "B", "C", "D", "E", "F")


def run(start, stations=ABCD, *, train="14", direction=1, day=DAY, **kw):
    """신분당선 열차 하나가 stations를 지나는 이벤트(행선지는 마지막 역, 하행 1)."""
    obs = trip(day, start, train_no=train, line=LINE, direction=direction, stations=stations, **kw)
    return [to_event(o) for o in obs]


def heading(events, statn):
    """행선지를 statn으로 바꾼 이벤트."""
    return [replace(e, dest_statn_id=statn, dest_name=f"{statn}행") for e in events]


def passes(events, day=DAY):
    """운행 이름 → 지난 역 차례."""
    return {r.train_no: [v.statn_id for v in r.visits] for r in build_runs(split_day(events, day))}


def test_turning_back_starts_a_new_pass():
    there = run(H6, ABCD, direction=1)
    back = run(H6 + 600, ("D", "C", "B", "A"), direction=0)
    runs = build_runs(split_day(there + back, DAY))
    assert {(r.train_no, r.direction, len(r.visits)) for r in runs} == {
        ("14-01", 1, 4),
        ("14-02", 0, 4),
    }


def test_long_gap_starts_a_new_pass():
    first = heading(run(H6, ("A", "B", "C")), "F")  # 마지막 기록은 C 출발(H6 + 270)
    assert passes(first + run(H6 + 270 + 1_800, ("D", "E", "F"))) == {"14-01": list(ABCDEF)}
    assert passes(first + run(H6 + 270 + 1_801, ("D", "E", "F"))) == {
        "14-01": ["A", "B", "C"],
        "14-02": ["D", "E", "F"],
    }


def test_records_after_the_terminal_are_dropped():
    events = run(H6, ABCD)  # D(행선지) 도착 H6 + 360, 출발 H6 + 390
    stray = replace(
        events[0], statn_id="C", status=ENTER, event_at=events[-1].event_at + timedelta(seconds=60)
    )
    kept = {(o.statn_id, o.status) for o in split_day([*events, stray], DAY)}
    assert ("C", ENTER) not in kept
    assert ("D", DEPART) in kept


def test_destination_is_the_most_frequent_value():
    # 아직 F로 가는 중인 열차. 행선지에 닿은 뒤의 기록은 버리므로 닿기 전에 바뀐 값으로 본다.
    events = heading(run(H6, ABCD), "F")
    events[-1] = replace(events[-1], dest_statn_id="A", dest_name="A행")
    [one] = build_runs(split_day(events, DAY))
    assert (one.dest_statn_id, one.dest_name) == ("F", "F행")


def test_empty_early_train_is_removed():
    five = 5 * 3600
    early = run(five + 5 * 60, ABCDEF, hop=490)  # C 출발 05:21:50, D 도착 05:29:30·출발 05:30
    assert passes(early) == {"14-01": ["D", "E", "F"]}
    on_time = run(five + 15 * 60, ABCDEF, hop=490)
    assert passes(on_time) == {"14-01": list(ABCDEF)}
    short = run(five + 5 * 60, ("A", "B", "C", "D", "E"), hop=490)  # 05:25 뒤로 D·E만 남는다
    assert passes(short) == {}


def test_fewer_than_three_stations_is_dropped():
    assert passes(run(H6, ("A", "B"))) == {}
    assert passes(run(H6, ("A", "B", "C"))) == {"14-01": ["A", "B", "C"]}


def test_flagged_and_other_days_are_ignored():
    today = run(H6, ABCD)
    tomorrow = run(H6, ABCD, train="15", day=DAY + timedelta(days=1))
    flagged = [replace(e, flag="stale") for e in run(H8, ABCD, train="16")]
    assert passes(today + tomorrow + flagged) == {"14-01": list(ABCD)}


def test_input_order_does_not_matter():
    events = (
        run(H6, ABCD)
        + run(H6 + 600, ("D", "C", "B", "A"), direction=0)
        + run(H8, ABCDEF, train="15")
    )
    shuffled = events[:]
    random.Random(7).shuffle(shuffled)
    assert len(passes(events)) == 3
    assert split_day(shuffled, DAY) == split_day(events, DAY)


def test_run_past_midnight_stays_in_the_day():
    late = run(24 * 3600 + 10 * 60 - 30, ABCD, hop=710)  # A 출발 24:10, D 도착 24:45
    obs = split_day(late, DAY)
    assert {o.service_date for o in obs} == {DAY}
    assert min(o.secs for o in obs) > 86_400
    [one] = build_runs(obs)
    assert one.service_date == DAY
    assert one.visits[-1].arr == 24 * 3600 + 45 * 60


def test_missing_destination_does_not_break():
    events = [replace(e, dest_statn_id=None, dest_name=None) for e in run(H6, ABCD)]
    [one] = build_runs(split_day(events, DAY))
    assert one.dest_name is None
    assert [v.statn_id for v in one.visits] == list(ABCD)


def test_load_runs_keeps_other_lines_as_they_are(tmp_path):
    d1, d2 = weekdays(2)
    nine = timetable([d1, d2], {"100": H8, "101": H8 + 600})
    there = [o for day in (d1, d2) for o in trip(day, H6, train_no="14", line=LINE, direction=1)]
    back = trip(d1, H6 + 600, train_no="14", line=LINE, direction=0, stations=("D", "C", "B", "A"))
    db = write_db(tmp_path / "c.sqlite", nine + there)  # 이벤트 표에는 첫 운행만 있다
    add_raw(db, [o for o in there if o.service_date == d1] + back)  # d2는 원본이 없다
    expected = build_runs(load_events(db, line="7호선"))
    assert load_runs(db, line="7호선") == expected
    runs = load_runs(db)
    assert [r for r in runs if r.line == "7호선"] == expected
    assert {(r.service_date, r.train_no) for r in runs if r.line == LINE} == {
        (d1, "14-01"),
        (d1, "14-02"),
    }
    assert load_runs(db, line=LINE, date_from=d2) == []


def test_broken_or_failed_responses_are_skipped(tmp_path):
    good = trip(DAY, H6, train_no="14", line=LINE, direction=1)
    db = add_raw(write_db(tmp_path / "c.sqlite", good), good)
    add_raw(db, trip(DAY, H8, train_no="15", line=LINE, direction=1), code="ERROR-500")
    seven = datetime(DAY.year, DAY.month, DAY.day, 7, tzinfo=KST)
    con = sqlite3.connect(db)
    for i, body in enumerate((b"not zlib", zlib.compress(b"{"), zlib.compress(b"[]"))):
        con.execute(
            "INSERT INTO raw_snapshots(line, received_at, code, body) VALUES (?, ?, 'INFO-000', ?)",
            (LINE, iso(seven + timedelta(seconds=30 * i)), body),
        )
    con.commit()
    con.close()
    assert [r.train_no for r in pass_runs(db, LINE, DAY)] == ["14-01"]


def test_raw_rows_counts_normal_responses_of_the_service_day(tmp_path):
    db = tmp_path / "c.sqlite"
    raw = Store(db)
    six = datetime(DAY.year, DAY.month, DAY.day, 6, tzinfo=KST)
    raw.add_snapshot(LINE, six, "INFO-000", "{}")
    raw.add_snapshot(LINE, six + timedelta(minutes=1), "ERROR-500", "{}")
    raw.add_snapshot(LINE, six + timedelta(hours=18, minutes=30), "INFO-000", "{}")  # 00:30
    raw.add_snapshot(LINE, six + timedelta(hours=19, minutes=10), "INFO-000", "{}")  # 다음날 01:10
    raw.add_snapshot("7호선", six, "INFO-000", "{}")
    raw.close()
    assert raw_rows(db, LINE, DAY) == 2
    assert raw_rows(db, LINE, DAY + timedelta(days=1)) == 1


def test_origin_departure_comes_from_the_next_station(tmp_path):
    """시발역에 일찍 들어와 선 열차는 출발이 안 찍히곤 한다. 도착 + 정차로 어림하면 몇 분 이르므로
    다음 역 출발에서 그날 같은 구간의 평소 시간(출발→출발 중앙값)을 뺀다(2026-12-18 원본 검산)."""
    regular = [  # A 출발 → B 출발이 120초(두 역 정차가 같다)
        o
        for k, start in enumerate((H8, H8 + 1200))
        for o in trip(DAY, start, train_no=str(20 + k), line=LINE, direction=1)
    ]

    def early(arrive):  # A에 일찍 들어와 서 있다가 H6 + 30에 떠났지만 출발은 안 찍혔다
        obs = trip(DAY, H6, train_no="14", line=LINE, direction=1)
        obs = [o for o in obs if (o.statn_id, o.status) != ("A", DEPART)]
        return [
            replace(o, secs=arrive) if (o.statn_id, o.status) == ("A", ARRIVE) else o for o in obs
        ]

    def first_visit(name, events):
        db = add_raw(write_db(tmp_path / name, events), events)
        return {r.train_no: r for r in pass_runs(db, LINE, DAY)}["14-01"].visits[0]

    filled = first_visit("c.sqlite", regular + early(H6 - 600))
    assert (filled.statn_id, filled.arr, filled.dep) == ("A", H6 - 600, H6 + 30)  # B 출발 - 120
    assert first_visit("alone.sqlite", early(H6 - 600)).dep is None  # 그날 그 구간 값이 없다
    assert first_visit("late.sqlite", regular + early(H6 + 60)).dep is None  # 도착보다 앞서게 된다
