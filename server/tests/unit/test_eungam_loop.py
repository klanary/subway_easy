"""6호선 응암 순환: 공식 시간표 행 → 운행표 → 경로.

새절에서 온 상행 열차는 응암에서 번호만 하행으로 바꿔 순환(역촌 → … → 구산)으로 들어간다. 손님은
내리지 않는다. 공식 시간표는 그 출발을 응암 상행에 하행 번호로 둔다. 아래 행은 따로 적지 않으면
실제 값이다(SearchSTNTimeTableByIDService, 2026-12-18 VM 캐시).
"""

from collections import defaultdict
from datetime import date

import pytest

from app.services.candidates import candidates
from app.services.raptor import search
from app.services.trips import TripsData
from ml.trips import build_trips
from tests.unit.test_ml_trips import STATIONS_DB, row, write_cache
from tests.unit.test_raptor import at

CODES = {
    "증산": "2618", "새절": "2617", "응암": "2611", "역촌": "2612",
    "불광": "2613", "독바위": "2614", "연신내": "2615", "구산": "2616",
}  # fmt: skip

# 줄마다: 시간표 파일의 방향(1 상행, 2 하행) · 열차 번호 · 행선 · 역 도착/출발 … 빈 시각은 "-"
WEEKDAY = """
1 6286 응암 증산 21:16:30/21:16:50 새절 21:18:10/21:18:40 응암 21:20:00/-
1 6297 신내 응암 -/21:20:30
2 6297 신내 역촌 21:22:10/21:22:30 불광 21:23:50/21:24:30 독바위 21:26:00/21:26:20
2 6297 신내 연신내 21:28:30/21:29:10 구산 21:30:30/21:31:00 응암 21:33:00/21:33:30
2 6297 신내 새절 21:34:50/21:35:20 증산 21:36:40/21:37:00
1 6288 응암 증산 21:24:30/21:24:50 새절 21:26:10/21:26:40 응암 21:28:00/-
1 6299 봉화산 응암 -/21:28:30
2 6299 봉화산 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30 독바위 21:34:00/21:34:20
2 6299 봉화산 연신내 21:36:30/21:37:10 구산 21:38:30/21:39:00 응암 21:41:00/21:41:30
2 6299 봉화산 새절 21:42:50/21:43:20 증산 21:44:40/21:45:00
1 6290 응암 증산 21:32:30/21:32:50 새절 21:34:10/21:34:40 응암 21:36:00/-
1 6301 신내 응암 -/21:36:30
2 6301 신내 역촌 21:38:10/21:38:30 불광 21:39:50/21:40:30 독바위 21:42:00/21:42:20
2 6301 신내 연신내 21:44:30/21:45:10 구산 21:46:30/21:47:00 응암 21:49:00/21:49:30
2 6301 신내 새절 21:50:50/21:51:20 증산 21:52:40/21:53:00
"""
FIRST_TRAIN = """
1 6011 신내 응암 -/05:37:00
2 6011 신내 역촌 05:38:40/05:39:00 불광 05:40:20/05:41:00 독바위 05:42:30/05:42:50
2 6011 신내 연신내 05:45:00/05:45:40 구산 05:47:00/05:47:30 응암 05:49:30/05:50:00
2 6011 신내 새절 05:51:10/05:51:40 증산 05:53:00/05:53:30
"""


def build(tmp_path, weekday: str = "", saturday: str = "") -> dict:
    """위와 같은 표를 시간표 캐시 파일로 써서 만든 운행표."""
    files: dict[str, list[dict]] = defaultdict(list)
    for day, table in ((1, weekday), (2, saturday)):
        for line in table.strip().splitlines():
            inout, train_no, dest, *stops = line.split()
            for station, times in zip(stops[::2], stops[1::2], strict=True):
                arr, dep = (t.replace("-", "00:00:00") for t in times.split("/"))
                files[f"{CODES[station]}_{day}_{inout}"].append(
                    row(train_no, arr, dep, dest=dest, inout=inout)
                )
    cache = write_cache(tmp_path, files)
    return build_trips(cache, STATIONS_DB, None, None, built_on=date(2026, 12, 18))


def clock(secs: int) -> str:
    return f"{secs // 3600:02}:{secs % 3600 // 60:02}:{secs % 60:02}"


def runs(data: dict, direction: str, day: int = 1) -> dict[str, str]:
    """{열차 번호: "역 도착/출발 …"}. 뒤쪽의 내리기만 하는 역들은 "|" 뒤에 온다."""
    out = {}
    for pattern in data["day_types"][str(day)]:
        if pattern["direction"] != direction:
            continue
        names = [data["stations"][i] for i in pattern["stops"]]
        for train_no, *_, times in pattern["trips"]:
            stops = [
                f"{name} {clock(arr)}/{clock(dep)}"
                for name, arr, dep in zip(names, times[::2], times[1::2], strict=True)
            ]
            if "last_board" in pattern:
                stops.insert(pattern["last_board"] + 1, "|")
            out[train_no] = " ".join(stops)
    return out


def journey_of(data: dict, origin: str, dest: str, depart: str):
    (journey,) = search(TripsData.from_artifact(data), origin, dest, at(depart))
    return journey


@pytest.fixture
def weekday(tmp_path):
    return build(tmp_path, WEEKDAY)


# --- 운행표 ---


def test_up_train_runs_on_into_the_loop(weekday):
    # 상행 6288이 응암에 닿고 30초 뒤 6299로 떠난다 → 6288의 운행이 구산까지 이어진다.
    # 순환 안에서 타는 것은 하행 번호의 운행(6299)이 맡으므로 뒤의 역은 내리기만 한다.
    assert runs(weekday, "상행")["6288"] == (
        "증산 21:24:30/21:24:50 새절 21:26:10/21:26:40 응암 21:28:00/21:28:30 |"
        " 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30 독바위 21:34:00/21:34:20"
        " 연신내 21:36:30/21:37:10 구산 21:38:30/21:39:00"
    )


def test_each_up_train_takes_the_loop_departure_after_it(weekday):
    up = runs(weekday, "상행")
    assert {no: text.split("응암 ")[1].split()[0] for no, text in up.items()} == {
        "6286": "21:20:00/21:20:30",
        "6288": "21:28:00/21:28:30",
        "6290": "21:36:00/21:36:30",
    }


def test_down_trains_still_start_in_the_loop(weekday):
    assert runs(weekday, "하행")["6299"] == (
        "역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30 독바위 21:34:00/21:34:20"
        " 연신내 21:36:30/21:37:10 구산 21:38:30/21:39:00 응암 21:41:00/21:41:30"
        " 새절 21:42:50/21:43:20 증산 21:44:40/21:45:00"
    )


def test_first_loop_train_starts_at_eungam(tmp_path):
    # 첫차 6011은 앞선 상행 도착이 없다(응암에서 시작한다).
    assert runs(build(tmp_path, FIRST_TRAIN), "상행") == {
        "6011": "응암 05:37:00/05:37:00 |"
        " 역촌 05:38:40/05:39:00 불광 05:40:20/05:41:00 독바위 05:42:30/05:42:50"
        " 연신내 05:45:00/05:45:40 구산 05:47:00/05:47:30"
    }


def test_last_loop_train_ends_inside_the_loop(tmp_path):
    table = """
1 6326 응암 증산 24:12:30/24:12:50 새절 24:14:10/24:14:40 응암 24:16:00/-
1 6337 독바위 응암 -/24:16:30
2 6337 독바위 역촌 24:18:10/24:18:30 불광 24:19:50/24:20:30 독바위 24:22:00/-
"""
    assert runs(build(tmp_path, table), "상행") == {
        "6326": "증산 24:12:30/24:12:50 새절 24:14:10/24:14:40 응암 24:16:00/24:16:30 |"
        " 역촌 24:18:10/24:18:30 불광 24:19:50/24:20:30 독바위 24:22:00/24:22:00"
    }


def test_up_train_without_a_loop_departure_ends_at_eungam(tmp_path):
    # 토요일 막차 6242는 순환으로 들어가지 않는다.
    table = "1 6242 응암 증산 24:00:40/24:01:00 새절 24:02:20/24:02:50 응암 24:04:00/-"
    assert runs(build(tmp_path, saturday=table), "상행", day=2) == {
        "6242": "증산 24:00:40/24:01:00 새절 24:02:20/24:02:50 응암 24:04:00/24:04:00"
    }


def test_missing_rows_do_not_join_different_trains(tmp_path):
    # 지어낸 예: 6286은 순환 출발이, 6301은 응암 도착이 시간표에서 빠졌다. 둘을 서로 잇거나
    # 사이의 6288에 잇지 않는다.
    table = """
1 6286 응암 새절 21:22:10/21:22:40 응암 21:24:00/-
1 6288 응암 새절 21:26:10/21:26:40 응암 21:28:00/-
1 6299 봉화산 응암 -/21:28:30
2 6299 봉화산 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30
1 6301 신내 응암 -/21:32:30
2 6301 신내 역촌 21:34:10/21:34:30 불광 21:35:50/21:36:30
"""
    assert runs(build(tmp_path, table), "상행") == {
        "6286": "새절 21:22:10/21:22:40 응암 21:24:00/21:24:00",
        "6288": "새절 21:26:10/21:26:40 응암 21:28:00/21:28:30 |"
        " 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30",
        "6301": "응암 21:32:30/21:32:30 | 역촌 21:34:10/21:34:30 불광 21:35:50/21:36:30",
    }


def test_loop_part_is_the_run_right_after_the_departure(tmp_path):
    # 지어낸 예: 같은 번호가 아침에도 다니면, 이 출발에 이어지는 저녁 운행을 잇는다.
    table = """
2 6299 봉화산 역촌 09:00:00/09:00:30 불광 09:01:50/09:02:30
1 6299 봉화산 응암 -/21:28:30
2 6299 봉화산 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30
"""
    assert runs(build(tmp_path, table), "상행") == {
        "6299": "응암 21:28:30/21:28:30 | 역촌 21:30:10/21:30:30 불광 21:31:50/21:32:30"
    }


def test_day_types_are_not_mixed(tmp_path):
    # 토요일 6247은 30초 전에 온 토요일 6236을 잇는다. 바로 그 초에 온 평일 6316이 아니다.
    weekday = "1 6316 응암 새절 23:27:50/23:28:20 응암 23:29:30/-"
    saturday = """
1 6236 응암 새절 23:27:20/23:27:50 응암 23:29:00/-
1 6247 공덕 응암 -/23:29:30
2 6247 공덕 역촌 23:31:10/23:31:30 불광 23:32:50/23:33:30 독바위 23:35:00/23:35:20
"""
    data = build(tmp_path, weekday, saturday)
    assert runs(data, "상행", day=1) == {"6316": "새절 23:27:50/23:28:20 응암 23:29:30/23:29:30"}
    assert runs(data, "상행", day=2) == {
        "6236": "새절 23:27:20/23:27:50 응암 23:29:00/23:29:30 |"
        " 역촌 23:31:10/23:31:30 불광 23:32:50/23:33:30 독바위 23:35:00/23:35:20"
    }


# --- 경로 ---


@pytest.mark.parametrize(
    ("origin", "dest", "departs", "arrives", "stops"),
    [
        ("새절", "역촌", "21:18:40", "21:22:10", ["새절", "응암", "역촌"]),
        ("응암", "역촌", "21:20:30", "21:22:10", ["응암", "역촌"]),
        (
            "증산",
            "구산",
            "21:16:50",
            "21:30:30",
            ["증산", "새절", "응암", "역촌", "불광", "독바위", "연신내", "구산"],
        ),
    ],
)
def test_route_into_the_loop_is_one_ride(weekday, origin, dest, departs, arrives, stops):
    journey = journey_of(weekday, origin, dest, "2026-12-18T21:15")
    (ride,) = journey.rides
    assert journey.transfers == 0
    # 번호·방향은 손님이 타는 응암·새절의 실시간과 같은 상행 번호다.
    assert (ride.line, ride.direction, ride.train_no) == ("6호선", "상행", "6286")
    assert f"{ride.departs_at:%H:%M:%S}" == departs and f"{ride.arrives_at:%H:%M:%S}" == arrives
    assert ride.stops == stops


def test_route_into_the_loop_offers_the_following_trains(weekday):
    trips = TripsData.from_artifact(weekday)
    (ride,) = journey_of(weekday, "새절", "역촌", "2026-12-18T21:15").rides
    assert [d.train_no for d in ride.departures] == ["6286", "6288"]
    assert [(c.train_no, f"{c.arrives_at:%H:%M:%S}") for c in candidates(trips, ride)] == [
        ("6286", "21:22:10"),
        ("6288", "21:30:10"),
        ("6290", "21:38:10"),
    ]


def test_boarding_inside_the_loop_uses_the_down_train(weekday):
    # 역촌의 실시간에는 하행 번호(6299)로만 나온다. 상행 번호의 운행을 안내하면 안 맞는다.
    trips = TripsData.from_artifact(weekday)
    (ride,) = journey_of(weekday, "역촌", "구산", "2026-12-18T21:21").rides
    assert (ride.direction, ride.train_no) == ("하행", "6297")
    assert [c.train_no for c in candidates(trips, ride)] == ["6297", "6299", "6301"]


@pytest.mark.parametrize(
    ("origin", "dest", "stops"),
    [
        ("응암", "새절", ["응암", "새절"]),
        ("구산", "새절", ["구산", "응암", "새절"]),
        ("연신내", "응암", ["연신내", "구산", "응암"]),
        ("독바위", "증산", ["독바위", "연신내", "구산", "응암", "새절", "증산"]),
    ],
)
def test_route_out_of_the_loop_does_not_go_round(tmp_path, origin, dest, stops):
    # 첫차뿐일 때도 응암 → 새절은 순환을 한 바퀴 돌지 않고 돌아온 열차(05:50)를 탄다.
    journey = journey_of(build(tmp_path, FIRST_TRAIN), origin, dest, "2026-12-18T05:30")
    (ride,) = journey.rides
    assert (ride.direction, ride.stops) == ("하행", stops)


def test_going_round_again_is_a_transfer_at_eungam(weekday):
    # 구산 → 역촌: 6297은 응암을 지나 새절로 나가므로 내려서 3분 30초 뒤의 순환 열차를 탄다.
    journey = journey_of(weekday, "구산", "역촌", "2026-12-18T21:30")
    assert [(r.train_no, r.alight_station) for r in journey.rides] == [
        ("6297", "응암"),
        ("6290", "역촌"),
    ]
    assert journey.transfers == 1
