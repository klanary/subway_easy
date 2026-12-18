"""RAPTOR 경로 검색(경로 설계 2026-11-18 §5.2). 손으로 만든 작은 운행표로 확인한다."""

from datetime import datetime

from app.core.clock import KST
from app.services.raptor import search
from app.services.trips import TripsData

STATIONS = ["A", "B", "C", "D"]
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


def test_loop_line_number_change_is_not_a_transfer():
    # 2호선 내선은 성수에서 열차 번호가 바뀐다(같은 차량이 계속 달림). 같은 노선·방향으로
    # 내린 역에서 5분 안에 이어지면 한 번 탄 것으로 본다(가짜 환승 방지).
    t1 = trip("2001", [(hm(8, 0), hm(8, 0)), (hm(8, 5), hm(8, 5))])
    t2 = trip("2101", [(hm(8, 6), hm(8, 6)), (hm(8, 10), hm(8, 10))])
    first = pattern("2호선", ["A", "B"], [t1], direction="내선")
    second = pattern("2호선", ["B", "C"], [t2], direction="내선")
    (journey,) = search(data(first, second), "A", "C", at("2026-11-18T07:55"))
    assert journey.transfers == 0
    (ride,) = journey.rides
    assert ride.stops == ["A", "B", "C"] and hhmm(ride.arrives_at) == "11-18 08:10"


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
