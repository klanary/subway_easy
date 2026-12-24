"""RAPTOR 경로 검색(경로 설계 2026-11-18 §5.2). 손으로 만든 작은 운행표로 확인한다."""

from datetime import datetime

import pytest

from app.core.clock import KST
from app.services.raptor import search
from app.services.trips import TripsData

STATIONS = ["A", "B", "C", "D", "성수", "총신대입구", "이수"]
DAY = 86_400  # 운행일 다음 날 0시


def hm(h: int, m: int, s: int = 0) -> int:
    return h * 3600 + m * 60 + s


def trip(no, times, *, express=0):
    """times: [(도착, 출발), ...] 운행일 0시부터 초."""
    return [no, express, "끝", 0, 0, [x for pair in times for x in pair]]


def pattern(line, stops, trips, direction="하행", **extra):
    return {"line": line, "direction": direction, "stops": [STATIONS.index(s) for s in stops],
            "trips": trips, **extra}  # fmt: skip


def data(*patterns) -> TripsData:
    return TripsData.from_artifact(
        {
            "kind": "trips-server",
            "version": 1,
            "built_on": "2026-11-18",
            "stations": STATIONS,
            "day_types": {"1": list(patterns), "2": [], "3": []},
        }  # fmt: skip
    )


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KST)


def hhmm(t: datetime) -> str:
    return t.strftime("%m-%d %H:%M")


DIRECT = pattern("1호선", ["A", "B", "C"], [
    trip("101", [(hm(8, 0), hm(8, 0)), (hm(8, 20), hm(8, 21)), (hm(8, 40), hm(8, 40))]),
])  # fmt: skip
TO_B = pattern("2호선", ["A", "B"], [trip("201", [(hm(8, 5), hm(8, 5)), (hm(8, 10), hm(8, 10))])])
B_TO_C = pattern(
    "3호선", ["B", "C"], [trip("301", [(hm(8, 10), hm(8, 10)), (hm(8, 30), hm(8, 30))])]
)


def through_train():
    """A-B-C-D를 5·5·10분에 가는 10분 간격 열차 둘. B까지만 탈 수 있다."""
    return pattern("6호선", ["A", "B", "C", "D"], [
        trip(no, [(t, t) for t in (start, start + 300, start + 600, start + 1200)])
        for no, start in (("T1", hm(8, 0)), ("T2", hm(8, 10)))
    ], last_board=1)  # fmt: skip


def test_direct_trip():
    (journey,) = search(data(DIRECT), "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 0 and hhmm(journey.arrives_at) == "11-18 08:40"
    (ride,) = journey.rides
    assert ride.train_no == "101" and ride.stops == ["A", "B", "C"] and ride.line == "1호선"
    assert hhmm(ride.departs_at) == "11-18 08:00"


def test_arrival_before_departure_in_the_data_does_not_hang():
    """앞 역을 떠나기 전에 닿는 잘못된 운행표가 와도 끝없이 돌지 않고 답한다."""
    there = pattern("2호선", ["A", "B"], [trip("1", [(hm(8, 0), hm(8, 5)), (hm(8, 4), hm(8, 4))])])
    back = pattern("2호선", ["B", "A"], [trip("2", [(hm(8, 0), hm(8, 5)), (hm(8, 4), hm(8, 4))])],
                   direction="상행")  # fmt: skip
    found = search(data(DIRECT, there, back, B_TO_C), "A", "C", at("2026-11-18T07:55"))
    assert found[0].transfers == 0


def test_pareto_keeps_faster_transfer_and_direct():
    found = search(data(DIRECT, TO_B, B_TO_C), "A", "C", at("2026-11-18T07:55"))
    assert [(j.transfers, hhmm(j.arrives_at)) for j in found] == [
        (0, "11-18 08:40"),
        (1, "11-18 08:30"),
    ]
    assert [r.line for r in found[1].rides] == ["2호선", "3호선"]


def test_more_transfers_not_faster_are_dropped():
    c_to_d = pattern(
        "4호선", ["B", "D"], [trip("401", [(hm(8, 11), hm(8, 11)), (hm(8, 15), hm(8, 15))])]
    )
    d_to_c = pattern(
        "5호선", ["D", "C"], [trip("501", [(hm(8, 16), hm(8, 16)), (hm(8, 35), hm(8, 35))])]
    )
    found = search(data(DIRECT, TO_B, B_TO_C, c_to_d, d_to_c), "A", "C", at("2026-11-18T07:55"))
    assert [j.transfers for j in found] == [0, 1]


def test_transfer_same_second_is_allowed():
    # 2호선이 B에 08:10:00에 닿고 3호선이 B를 08:10:00에 떠난다(걷는 시간 0).
    found = search(data(TO_B, B_TO_C), "A", "C", at("2026-11-18T08:00"))
    assert [hhmm(j.arrives_at) for j in found] == ["11-18 08:30"]


def test_express_skipping_destination_is_not_used():
    express = pattern("9호선", ["A", "C"], [
        trip("9501", [(hm(8, 0), hm(8, 0)), (hm(8, 10), hm(8, 10))], express=1),
    ])  # fmt: skip
    local = pattern("9호선", ["A", "B", "C"], [
        trip("9001", [(hm(8, 2), hm(8, 2)), (hm(8, 12), hm(8, 12)), (hm(8, 20), hm(8, 20))]),
    ])  # fmt: skip
    (journey,) = search(data(express, local), "A", "B", at("2026-11-18T07:55"))
    assert [r.train_no for r in journey.rides] == ["9001"]
    assert hhmm(journey.arrives_at) == "11-18 08:12"


def test_after_midnight_trip_is_reachable():
    late = pattern("1호선", ["A", "B"], [
        trip("199", [(DAY + hm(0, 20), DAY + hm(0, 20)), (DAY + hm(0, 30), DAY + hm(0, 30))]),
    ])  # fmt: skip
    (journey,) = search(data(late), "A", "B", at("2026-11-18T23:50"))
    assert hhmm(journey.rides[0].departs_at) == "11-19 00:20"


def test_after_last_train_uses_next_service_day():
    (journey,) = search(data(DIRECT), "A", "C", at("2026-11-18T23:59"))
    assert hhmm(journey.rides[0].departs_at) == "11-19 08:00"


def test_before_5am_considers_previous_service_day():
    late = pattern("1호선", ["A", "B"], [
        trip("199", [(DAY + hm(0, 30), DAY + hm(0, 30)), (DAY + hm(0, 40), DAY + hm(0, 40))]),
    ])  # fmt: skip
    (journey,) = search(data(late), "A", "B", at("2026-11-19T00:10"))
    assert hhmm(journey.rides[0].departs_at) == "11-19 00:30"


def test_unknown_station_returns_empty():
    assert search(data(DIRECT), "A", "없음", at("2026-11-18T07:55")) == []
    assert search(data(DIRECT), "A", "A", at("2026-11-18T07:55")) == []


def test_at_most_five_results():
    assert len(search(data(DIRECT, TO_B, B_TO_C), "A", "C", at("2026-11-18T07:55"))) <= 5


def test_backtrack_uses_previous_round_record_of_boarding_stop():
    # 1라운드: A→B 느린 직행(08:30 도착). 2라운드에 C를 거쳐 B에 더 일찍(08:12) 닿지만,
    # 같은 2라운드에 B에서 D로 가는 열차는 1라운드 도착(08:30)으로 탄 것이다.
    slow = pattern("1호선", ["A", "B"], [trip("1", [(hm(8, 0), hm(8, 0)), (hm(8, 30), hm(8, 30))])])
    a_c = pattern("2호선", ["A", "C"], [trip("2", [(hm(8, 1), hm(8, 1)), (hm(8, 5), hm(8, 5))])])
    c_b = pattern("3호선", ["C", "B"], [trip("3", [(hm(8, 6), hm(8, 6)), (hm(8, 12), hm(8, 12))])])
    b_d = pattern(
        "4호선", ["B", "D"], [trip("4", [(hm(8, 31), hm(8, 31)), (hm(8, 40), hm(8, 40))])]
    )
    found = search(data(slow, a_c, c_b, b_d), "A", "D", at("2026-11-18T07:55"))
    for journey in found:
        assert journey.rides[0].board_station == "A"
        for before, after in zip(journey.rides, journey.rides[1:], strict=False):
            assert before.alight_station == after.board_station
            assert before.arrives_at <= after.departs_at


def test_first_ride_boards_latest_train_that_makes_connection():
    # 08:00과 08:10 열차 모두 B에서 08:20 열차를 탈 수 있다 → 늦게 떠나는 08:10을 안내한다.
    a_b = pattern("1호선", ["A", "B"], [
        trip("11", [(hm(8, 0), hm(8, 0)), (hm(8, 5), hm(8, 5))]),
        trip("13", [(hm(8, 10), hm(8, 10)), (hm(8, 15), hm(8, 15))]),
    ])  # fmt: skip
    b_c = pattern(
        "2호선", ["B", "C"], [trip("21", [(hm(8, 20), hm(8, 20)), (hm(8, 30), hm(8, 30))])]
    )
    (journey,) = search(data(a_b, b_c), "A", "C", at("2026-11-18T07:55"))
    assert journey.rides[0].train_no == "13" and hhmm(journey.departs_at) == "11-18 08:10"
    assert hhmm(journey.arrives_at) == "11-18 08:30"


def test_ride_lists_chosen_and_next_departure():
    two = pattern("1호선", ["A", "B"], [
        trip("11", [(hm(8, 0), hm(8, 0)), (hm(8, 5), hm(8, 5))]),
        trip("13", [(hm(8, 10), hm(8, 10)), (hm(8, 15), hm(8, 15))]),
    ])  # fmt: skip
    (journey,) = search(data(two), "A", "B", at("2026-11-18T07:55"))
    departures = journey.rides[0].departures
    assert [(d.train_no, hhmm(d.departs_at)) for d in departures] == [
        ("11", "11-18 08:00"),
        ("13", "11-18 08:10"),
    ]


def run(no, *times):
    """정차마다 도착 = 출발인 운행."""
    return trip(no, [(t, t) for t in times])


def numbers(ride) -> list[str]:
    return [d.train_no for d in ride.departures]


# 4호선 상행처럼 종착역이 다른 열차가 번갈아 온다: C행 08:00·08:20, D행 08:10.
TO_C = pattern("4호선", ["A", "B", "C"], [
    run("C1", hm(8, 0), hm(8, 5), hm(8, 9)),
    run("C2", hm(8, 20), hm(8, 25), hm(8, 29)),
])  # fmt: skip
TO_D = pattern("4호선", ["A", "B", "C", "D"], [
    run("D1", hm(8, 10), hm(8, 15), hm(8, 19), hm(8, 25)),
])  # fmt: skip


@pytest.mark.parametrize("patterns", [(TO_C, TO_D), (TO_D, TO_C)])
def test_next_departure_may_have_another_terminal(patterns):
    (journey,) = search(data(*patterns), "A", "B", at("2026-11-18T07:55"))
    assert numbers(journey.rides[0]) == ["C1", "D1"]


def test_next_departure_must_reach_the_alighting_station():
    # D까지는 D행만 간다. C행(C2)도, 반대 방향이나 다른 노선의 열차도 그다음 열차가 아니다.
    later = pattern("4호선", ["A", "B", "C", "D"], [
        run("D3", hm(8, 40), hm(8, 45), hm(8, 49), hm(8, 55)),
    ])  # fmt: skip
    other_line = pattern("1호선", ["A", "D"], [run("L1", hm(8, 30), hm(8, 59))])
    other_way = pattern("4호선", ["A", "D"], [run("U1", hm(8, 31), hm(8, 59))], direction="상행")
    trips = data(TO_C, TO_D, later, other_line, other_way)
    (journey,) = search(trips, "A", "D", at("2026-11-18T07:55"))
    assert numbers(journey.rides[0]) == ["D1", "D3"]


def test_first_ride_boards_latest_train_of_another_terminal():
    # C행 08:00을 타도, D행 08:10을 타도 B에서 08:20 열차를 탄다 → 08:10을 안내한다.
    b_c = pattern("7호선", ["B", "성수"], [run("71", hm(8, 20), hm(8, 30))])
    (journey,) = search(data(TO_C, TO_D, b_c), "A", "성수", at("2026-11-18T07:55"))
    assert [r.train_no for r in journey.rides] == ["D1", "71"]
    assert numbers(journey.rides[0]) == ["D1", "C2"]
    assert hhmm(journey.arrives_at) == "11-18 08:30"


def test_renumbered_train_is_not_swapped_for_another_train():
    # 2101은 2001이 성수에서 번호만 바꾼 것이다. 뒤에 떠나 앞질러 온 2901로 바꾸면 갈아타게 된다.
    through = pattern("2호선", ["A", "B", "성수"], [run("2001", hm(8, 0), hm(8, 3), hm(8, 5))])
    other = pattern("2호선", ["A", "성수", "D"], [run("2901", hm(8, 1), hm(8, 5), hm(8, 9))])
    goes_on = pattern("2호선", ["성수", "C"], [run("2101", hm(8, 6), hm(8, 10))])
    (journey,) = search(data(through, other, goes_on), "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 0 and journey.rides[0].train_no == "2001"
    assert numbers(journey.rides[0]) == ["2001", "2901"]


def test_renumbered_train_moves_back_together_with_its_next_part():
    # 2001(→2101)을 타도, 4분 뒤의 2003(→2103)을 타도 C에서 같은 열차를 탄다 → 2003이다.
    # 뒤 구간만 2103으로 늦추고 앞은 2001로 두면 서로 다른 열차가 한 열차로 합쳐진다.
    first = pattern("2호선", ["A", "성수"], [run("2001", hm(8, 0), hm(8, 5))])
    second = pattern("2호선", ["D", "A", "성수"], [run("2003", hm(8, 1), hm(8, 4), hm(8, 9))])
    goes_on = pattern("2호선", ["성수", "C"], [
        run("2101", hm(8, 6), hm(8, 10)), run("2103", hm(8, 10), hm(8, 14)),
    ])  # fmt: skip
    c_b = pattern("7호선", ["C", "B"], [run("71", hm(8, 20), hm(8, 30))])
    (journey,) = search(data(first, second, goes_on, c_b), "A", "B", at("2026-11-18T07:55"))
    assert [r.train_no for r in journey.rides] == ["2003", "71"]


def two_runs(line, via, first_no, second_no, *, first_goes_on=False, second_from_before=False):
    """A → via(08:05 도착) 운행과 via(08:06 출발) → C 운행.

    first_goes_on: 앞 열차가 via를 지나 B로 간다. second_from_before: 뒤 열차가 D에서 온다.
    """
    first = [("A", hm(8, 0)), (via, hm(8, 5))] + [("B", hm(8, 9))] * first_goes_on
    second = [("D", hm(8, 2))] * second_from_before + [(via, hm(8, 6)), ("C", hm(8, 10))]
    return data(*(
        pattern(line, [s for s, _ in run], [trip(no, [(t, t) for _, t in run])], direction="내선")
        for no, run in ((first_no, first), (second_no, second))
    ))  # fmt: skip


def test_loop_line_number_change_is_not_a_transfer():
    # 2호선 본선은 성수에서 열차 번호가 바뀐다(같은 차량이 계속 달림) → 한 번 탄 것이다.
    trips = two_runs("2호선", "성수", "2001", "2101")
    (journey,) = search(trips, "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 0
    (ride,) = journey.rides
    assert ride.stops == ["A", "성수", "C"] and hhmm(ride.arrives_at) == "11-18 08:10"


@pytest.mark.parametrize(
    ("line", "via", "first_no", "second_no", "runs"),
    [
        # 두 열차가 모두 지나가는 역, 한쪽만 끝나거나 시작하는 역
        ("2호선", "성수", "2001", "2101", {"first_goes_on": True, "second_from_before": True}),
        ("2호선", "성수", "2001", "2101", {"second_from_before": True}),
        ("2호선", "성수", "2001", "2101", {"first_goes_on": True}),
        # 끝나고 시작해도 다른 열차: 성수지선(1xxx), 종착 열차에서 그 역 출발 열차로
        ("2호선", "성수", "2473", "1705", {}),
        ("2호선", "성수", "1578", "2218", {}),
        ("1호선", "B", "K955", "K437", {}),
        ("신분당선", "B", None, None, {}),
    ],
)
def test_changing_trains_on_the_same_line_is_a_transfer(line, via, first_no, second_no, runs):
    trips = two_runs(line, via, first_no, second_no, **runs)
    (journey,) = search(trips, "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 1
    assert [(r.train_no, r.board_station, r.alight_station) for r in journey.rides] == [
        (first_no, "A", via),
        (second_no, via, "C"),
    ]


def test_express_then_local_is_listed_with_the_direct_local():
    # 급행은 C에 서지 않는다. B에서 앞서가던 일반으로 갈아타면 바로 가는 일반보다 빠르다.
    local = pattern("9호선", ["A", "B", "C", "D"], [
        trip(no, [(t, t) for t in (start, start + 1200, start + 1500, start + 1800)])
        for no, start in (("C1", hm(7, 50)), ("C3", hm(8, 0)))
    ])  # fmt: skip
    express = pattern("9호선", ["A", "B", "D"], [
        trip("E1", [(t, t) for t in (hm(8, 1), hm(8, 9), hm(8, 15))], express=1),
    ])  # fmt: skip
    found = search(data(local, express), "A", "C", at("2026-11-18T07:55"))
    assert [[(r.train_no, r.alight_station) for r in j.rides] for j in found] == [
        [("C3", "C")],
        [("E1", "B"), ("C1", "C")],
    ]
    assert [(j.transfers, hhmm(j.arrives_at)) for j in found] == [
        (0, "11-18 08:25"),
        (1, "11-18 08:15"),
    ]


def test_stops_after_last_board_are_alight_only():
    # 6호선 응암 순환: 번호가 바뀐 뒤의 역은 내리기만 한다(타는 것은 바뀐 번호의 운행이 맡는다).
    trips = data(through_train())
    (journey,) = search(trips, "A", "D", at("2026-11-18T07:55"))
    assert journey.transfers == 0 and journey.rides[0].stops == ["A", "B", "C", "D"]
    assert search(trips, "C", "D", at("2026-11-18T07:55")) == []


def test_earlier_train_is_not_caught_at_an_alight_only_stop():
    # 1호선으로 C에 먼저 닿아도 앞 열차(T1, C 08:10)는 C에서 탈 수 없다 → T2를 그대로 타고 간다.
    shortcut = pattern(
        "1호선", ["A", "C"], [trip("101", [(hm(8, 6), hm(8, 6)), (hm(8, 9), hm(8, 9))])]
    )
    found = search(data(through_train(), shortcut), "A", "D", at("2026-11-18T08:05"))
    assert [(j.transfers, hhmm(j.arrives_at)) for j in found] == [(0, "11-18 08:30")]


# 4호선 총신대입구와 7호선 이수는 역 id가 둘이지만 한 환승역이다.
LINE4 = pattern("4호선", ["A", "총신대입구", "B"], [
    trip("4001", [(hm(8, 0), hm(8, 0)), (hm(8, 2), hm(8, 3)), (hm(8, 6), hm(8, 6))]),
])  # fmt: skip
LINE7 = pattern("7호선", ["C", "이수", "D"], [
    trip("7001", [(hm(8, 1), hm(8, 1)), (hm(8, 4), hm(8, 5)), (hm(8, 7), hm(8, 7))]),
])  # fmt: skip


@pytest.mark.parametrize(
    ("origin", "dest", "expected"),
    [
        ("A", "D", [("4호선", "A", "총신대입구"), ("7호선", "이수", "D")]),
        ("A", "이수", [("4호선", "A", "총신대입구")]),
        ("C", "총신대입구", [("7호선", "C", "이수")]),
        ("이수", "B", [("4호선", "총신대입구", "B")]),
        ("총신대입구", "D", [("7호선", "이수", "D")]),
    ],
)
def test_chongshin_and_isu_are_one_interchange(origin, dest, expected):
    (journey,) = search(data(LINE4, LINE7), origin, dest, at("2026-11-18T07:55"))
    assert [(r.line, r.board_station, r.alight_station) for r in journey.rides] == expected


def test_no_route_between_two_names_of_one_interchange():
    # 이미 그 역에 있다. 한 바퀴 돌아오는 열차를 찾아 주지 않는다.
    back = pattern("4호선", ["총신대입구", "A"], [
        trip("4002", [(hm(8, 0), hm(8, 0)), (hm(8, 2), hm(8, 2))]),
    ])  # fmt: skip
    to_isu = pattern("7호선", ["A", "이수"], [
        trip("7002", [(hm(8, 3), hm(8, 3)), (hm(8, 5), hm(8, 5))]),
    ])  # fmt: skip
    assert search(data(back, to_isu), "총신대입구", "이수", at("2026-11-18T07:55")) == []


def single(line, train_no, *stops, direction="하행", **extra):
    """(역, 시각) 정차들을 지나는 열차 한 대짜리 패턴."""
    times = [(t, t) for _, t in stops]
    return pattern(line, [s for s, _ in stops], [trip(train_no, times)], direction, **extra)


def rides_of(journey):
    return [(r.train_no, r.board_station, r.alight_station) for r in journey.rides]


def test_boards_the_same_express_ahead_instead_of_going_back():
    # 둔촌오륜(B) → 급행역(D): 앞 역(A)으로 되돌아가지 않아도 다음 급행역(C)에서 같은 급행을 탄다.
    trips = data(
        single("9호선", "C9098", ("B", hm(13, 32)), ("A", hm(13, 34)), direction="상행"),
        single("9호선", "C9117", ("A", hm(13, 40)), ("B", hm(13, 42)), ("C", hm(13, 44))),
        single("9호선", "E9607", ("A", hm(13, 44)), ("C", hm(13, 48)), ("D", hm(14, 11))),
    )
    (journey,) = search(trips, "B", "D", at("2026-11-18T13:30"))
    assert rides_of(journey) == [("C9117", "B", "C"), ("E9607", "C", "D")]
    assert hhmm(journey.departs_at) == "11-18 13:42" and hhmm(journey.arrives_at) == "11-18 14:11"


def test_moving_the_boarding_stop_does_not_break_a_number_change():
    # 늦게 나가 B에서 같은 열차를 탈 수 있어도, 갈아타지 않고 가는 길을 환승으로 바꾸지 않는다.
    trips = data(
        single("2호선", "2001", ("A", hm(8, 0)), ("성수", hm(8, 5))),
        single("2호선", "2101", ("성수", hm(8, 6)), ("B", hm(8, 10)), ("C", hm(8, 15))),
        single("3호선", "301", ("A", hm(8, 4)), ("B", hm(8, 9))),
    )
    (journey,) = search(trips, "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 0 and rides_of(journey) == [("2001", "A", "C")]


def test_boarding_stop_is_not_moved_to_an_alight_only_stop():
    trips = data(
        through_train(),
        single("1호선", "101", ("성수", hm(7, 50)), ("A", hm(7, 58))),
        single("3호선", "301", ("성수", hm(8, 5)), ("C", hm(8, 9))),
    )
    (journey,) = search(trips, "성수", "D", at("2026-11-18T07:45"))
    assert rides_of(journey) == [("101", "성수", "A"), ("T1", "A", "D")]


def test_boards_ahead_at_the_interchange_with_two_names():
    # 7호선을 타러 C로 돌아가지 않고, 4호선으로 총신대입구에 가서 이수에서 같은 열차를 탄다.
    trips = data(
        single("3호선", "301", ("A", hm(8, 0)), ("C", hm(8, 4))),
        single("7호선", "7001", ("C", hm(8, 5)), ("이수", hm(8, 12)), ("D", hm(8, 20))),
        single("4호선", "4001", ("A", hm(8, 6)), ("총신대입구", hm(8, 10))),
    )
    (journey,) = search(trips, "A", "D", at("2026-11-18T07:55"))
    assert rides_of(journey) == [("4001", "A", "총신대입구"), ("7001", "이수", "D")]
