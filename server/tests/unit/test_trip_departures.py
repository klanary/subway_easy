"""운행표에서 한 역의 출발을 뽑는다. 역 시간표와 도착 채우기가 이것 하나만 본다(2026-12-24)."""

from datetime import datetime

from app.core.clock import KST
from app.services.stop_order import goes_via
from app.services.trips import TripsData

THU = datetime(2026, 11, 19, tzinfo=KST)  # 평일


def pattern(line, direction, stops, *trips, last_board=None):
    out = {"line": line, "direction": direction, "stops": stops, "trips": list(trips)}
    return out if last_board is None else {**out, "last_board": last_board}


def run(no, dest, *times, express=0, source=0):
    """(도착, 출발)을 분으로 적은 운행 하나."""
    return [no, express, dest, source, 0, [60 * t for pair in times for t in pair]]


def trips_of(stations, days):
    return TripsData.from_artifact(
        {"kind": "trips-server", "version": 1, "built_on": "2026-11-18", "stations": stations,
         "day_types": {str(d): patterns for d, patterns in days.items()}}
    )  # fmt: skip


def ask(data, station, line, direction, hour, minute=0, *, count=4, day=THU):
    after = day.replace(hour=hour, minute=minute)
    found = data.departures(
        station, line, direction, after, count, ends_here=lambda dest: dest == station
    )
    return [(f"{t.departs_at:%d %H:%M}", t.train_no, t.destination) for t in found]


AB = ["가", "나", "다"]


def test_departures_from_several_patterns_in_time_order():
    data = trips_of(AB, {1: [
        pattern("5호선", "하행", [0, 1, 2], run("1", "다", (480, 480), (483, 484), (490, 490)),
                run("3", "다", (500, 500), (503, 504), (510, 510))),
        pattern("5호선", "하행", [1, 2], run("2", "다", (494, 494), (500, 500), express=1)),
        pattern("5호선", "상행", [2, 1, 0], run("9", "가", (480, 480), (490, 491), (495, 495))),
        pattern("1호선", "하행", [1, 2], run("8", "다", (485, 485), (490, 490))),
    ]})  # fmt: skip
    assert ask(data, "나", "5호선", "하행", 8, 4, count=3) == [
        ("19 08:04", "1", "다"), ("19 08:14", "2", "다"), ("19 08:24", "3", "다"),
    ]  # fmt: skip
    assert ask(data, "나", "5호선", "하행", 8, 5, count=1) == [("19 08:14", "2", "다")]
    assert ask(data, "다", "5호선", "하행", 8) == []  # 종착역에 닿는 열차
    assert ask(data, "없는역", "5호선", "하행", 8) == []


def test_after_midnight_shows_last_night_and_late_night_shows_next_morning():
    late = run("7", "다", (1450, 1450), (1460, 1460))  # 24:10 출발
    first = run("1", "다", (330, 330), (340, 340))
    data = trips_of(AB, {1: [pattern("5호선", "하행", [0, 2], first, late)]})
    assert ask(data, "가", "5호선", "하행", 0, 5) == [
        ("19 00:10", "7", "다"), ("19 05:30", "1", "다"),
        ("20 00:10", "7", "다"), ("20 05:30", "1", "다"),
    ]  # fmt: skip
    assert ask(data, "가", "5호선", "하행", 23, 50, count=2) == [
        ("20 00:10", "7", "다"), ("20 05:30", "1", "다"),
    ]  # fmt: skip


def test_no_runs_today_is_unknown_not_tomorrows_first_train():
    # 2026-11-22 일요일 낮에, 주말 실측이 없어 월요일 첫차가 다음 열차로 보였다.
    first = run(None, "다", (330, 330), (340, 340), source=1)
    data = trips_of(AB, {1: [pattern("신분당선", "하행", [0, 2], first)]})
    assert ask(data, "가", "신분당선", "하행", 12, day=THU.replace(day=22)) == []


def test_train_that_leaves_the_known_line_still_departs():
    # 서해선 일산행은 대곡 뒤의 역이 운행표에 없다. 대곡에서 떠나는 것은 맞다.
    data = trips_of(AB, {1: [
        pattern("서해선", "상행", [0, 1], run("7102", "일산", (480, 480), (490, 491), source=1)),
        pattern("서해선", "상행", [0, 1], run("7104", "나", (500, 500), (510, 511), source=1)),
    ]})  # fmt: skip
    # 나에서 끝나는 7104는 없고, 다음은 이튿날의 7102다.
    assert ask(data, "나", "서해선", "상행", 8, count=2) == [
        ("19 08:11", "7102", "일산"), ("20 08:11", "7102", "일산"),
    ]  # fmt: skip


def test_train_that_changes_number_shows_where_it_goes_next():
    # 6호선 6002는 응암에서 6013이 되어 순환을 돌고 신내로 간다. 응암에서 "응암행"이라 하지 않는다.
    inbound = run("6002", "응암", (480, 480), (483, 484), (486, 487), (490, 490))
    outbound = run("6013", "신내", (486, 487), (490, 491), (494, 495), (498, 498))
    data = trips_of(["새절", "응암", "역촌", "구산"], {1: [
        pattern("6호선", "상행", [0, 1, 2, 3], inbound, last_board=1),
        pattern("6호선", "하행", [2, 3, 1, 0], outbound),
    ]})  # fmt: skip
    assert ask(data, "응암", "6호선", "상행", 8, count=1) == [("19 08:04", "6013", "신내")]
    assert ask(data, "새절", "6호선", "상행", 8, count=1) == [("19 08:00", "6002", "응암")]
    assert ask(data, "역촌", "6호선", "상행", 8) == []  # 순환 안은 바뀐 번호(하행)가 맡는다


def test_train_that_changes_number_passes_the_loop_on_its_way():
    # 응암 순환 상행: 신내행도 역촌을 지난다. 남은 정차에 신내가 없다고 거르면 다음 열차가 사라진다.
    inbound = run("6002", "응암", (480, 480), (483, 484), (486, 487), (490, 490))
    outbound = run("6013", "신내", (486, 487), (490, 491), (494, 495), (498, 498), (520, 520))
    data = trips_of(["새절", "응암", "역촌", "구산", "신내"], {1: [
        pattern("6호선", "상행", [0, 1, 2, 3], inbound, last_board=1),
        pattern("6호선", "하행", [2, 3, 1, 0, 4], outbound),
    ]})  # fmt: skip
    assert goes_via(data, "6호선", "상행", "응암", "역촌", "신내")
    assert not goes_via(data, "6호선", "상행", "새절", "역촌", "신내")  # 6002는 응암까지만 탄다
