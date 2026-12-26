"""갈라지는 방향은 행선지마다 한 대씩 보인다(2026-12-25). 전 역의 답은 test_replay.py가 본다."""

from datetime import date

import pytest

from app.models.schemas import Train
from app.services.every_branch import uncovered
from app.services.measured import MeasuredData
from app.services.trips import DayTrips, Pattern, TripsData
from tests.position_helpers import answer_arrivals, answer_positions, arrival, position_row
from tests.timetable_helpers import secs

NAMES = ["군자", "강동", "길동", "상일동", "하남검단산", "둔촌동", "마천", "장한평"]
HANAM = ["군자", "강동", "길동", "상일동", "하남검단산"]
SHORT = ["군자", "강동", "길동", "상일동"]
MACHEON = ["군자", "강동", "둔촌동", "마천"]


@pytest.fixture
def now_lines() -> list[str]:
    """[지금]의 열차를 위치로 바로잡는 노선."""
    return []


@pytest.fixture
def test_settings(test_settings, now_lines):
    return test_settings.model_copy(update={"position_now_lines": now_lines})


def run(services, *rows):
    """`rows`는 (길, 군자 출발 "HH:MM"). 역마다 1분 간다."""
    patterns = []
    for path, at in rows:
        start = secs(f"{at}:00")
        times = [t for i in range(len(path)) for t in (start + i * 60, start + i * 60)]
        stops = tuple(NAMES.index(n) for n in path)
        patterns.append(
            Pattern("5호선", "하행", stops, [[f"5{at[-2:]}", 0, path[-1], 0, 0, times]])
        )
    days = {day: DayTrips(NAMES, patterns) for day in (1, 2, 3)}
    services.measured.replace_trips(TripsData(date.today(), days, NAMES))


async def down(client, station="군자", **params):
    body = (await client.get(f"/v1/stations/{station}/arrivals", params=params)).json()
    return [g for g in body["groups"] if (g["line"], g["direction"]) == ("5호선", "하행")]


def ends(group):
    return [t["destination"] for t in group["trains"]]


# 시험 시계는 2026-11-03 08:00
async def test_adds_the_first_train_of_the_other_branch(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, (HANAM, "08:03"), (HANAM, "08:09"), (HANAM, "08:12"), (MACHEON, "08:15"),
        (MACHEON, "08:20"))  # fmt: skip
    (group,) = await down(client)
    assert ends(group) == ["하남검단산", "하남검단산", "마천"]
    assert group["trains"][2]["message"] == "08:15 출발"


@pytest.mark.parametrize("now_lines", [["5호선"]])
async def test_far_train_on_its_way_does_not_hide_the_other_branch(client, services, respx_mock):
    """위치로 아는 먼 열차(08:31)까지 채우면, 그 앞의 시간표 열차(마천행 08:16)를 찾지 않게 된다."""
    services.measured.replace(
        MeasuredData.from_artifacts(
            {"kind": "b1-server", "version": 1, "as_of": "2026-11-02", "stations": {}},
            {"kind": "b2-server", "version": 1, "hops": {}},
        )
    )
    long = {end[-1]: ["장한평", *end] for end in (HANAM, MACHEON)}
    rows = [
        ("하남검단산", "08:02"),
        ("하남검단산", "08:08"),
        ("마천", "08:15"),
        ("하남검단산", "08:30"),
    ]
    run(services, *((long[end], at) for end, at in rows))
    answer_arrivals(respx_mock, [
        arrival("1005", "하행", barvl=sec, msg="", no=no)
        | {"statnNm": "군자(능동)", "bstatnNm": "하남검단산"}
        | {"trainLineNm": "하남검단산행 - 아차산방면"}
        for sec, no in (("180", "502"), ("540", "508"))
    ])  # fmt: skip
    answer_positions(respx_mock, [
        position_row("530") | {"statnNm": "장한평", "updnLine": "1", "statnTnm": "하남검단산"}
    ])  # fmt: skip
    (group,) = await down(client)
    assert ends(group) == ["하남검단산", "하남검단산", "마천"]


async def test_line_that_only_ends_early_keeps_two(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, (SHORT, "08:03"), (SHORT, "08:09"), (HANAM, "08:12"))
    (group,) = await down(client)
    assert ends(group) == ["상일동", "상일동"]


async def test_far_away_train_is_not_added(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, (HANAM, "08:03"), (HANAM, "08:09"), (MACHEON, "11:00"))
    (group,) = await down(client)
    assert ends(group) == ["하남검단산", "하남검단산"]


async def test_picked_time_adds_the_other_branch(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, *((HANAM, f"10:{m:02d}") for m in (3, 9, 12, 15)), (MACHEON, "10:18"))
    (group,) = await down(client, at="2026-11-03T10:00:00+09:00")
    assert ends(group) == ["하남검단산"] * 4 + ["마천"]


async def test_timetable_adds_the_other_branch(client, services):
    run(services, (HANAM, "10:03"), (HANAM, "10:09"), (HANAM, "10:12"), (MACHEON, "10:18"))
    ask = {"line": "5호선", "direction": "하행", "count": 2, "from": "2026-11-03T10:00:00+09:00"}
    body = (await client.get("/v1/stations/군자/timetable", params=ask)).json()
    assert ends(body) == ["하남검단산", "하남검단산", "마천"]


async def test_asking_one_way_does_not_add_the_other(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, (HANAM, "08:03"), (HANAM, "08:09"), (MACHEON, "08:15"))
    (group,) = await down(client, line="5호선", towards="아차산")
    assert ends(group) == ["하남검단산", "하남검단산"]


async def test_estimated_train_can_open_the_group_of_its_branch(client, services, respx_mock):
    """금천구청 화면이 통째로 실패했다(2026-12-25 17:06). 초 단위 시간이 없는 세 번째 열차가
    새 묶음의 첫 열차였다."""
    run(services, *((path, f"08:{m:02d}") for path in (HANAM, MACHEON) for m in (3, 9)))
    answer_arrivals(respx_mock, [
        arrival("1005", "하행", msg=f"[{n}]번째 전역 (군자)", no=no) | {
            "statnNm": "강동", "bstatnNm": dest, "trainLineNm": f"{dest}행 - 길동방면",
        }
        for n, no, dest in (
            (2, "5001", "하남검단산"), (3, "5003", "하남검단산"), (4, "5005", "마천"),
        )
    ])  # fmt: skip
    groups = await down(client, "강동")
    assert [(ends(g), g["source"]) for g in groups] == [
        (["하남검단산", "하남검단산"], "realtime"), (["마천"], "realtime"),
    ]  # fmt: skip


async def test_next_station_is_blank_where_trains_part(client, services, respx_mock):
    answer_arrivals(respx_mock, [])
    run(services, (HANAM, "08:03"), (MACHEON, "08:09"))
    (mixed,) = await down(client, "강동")
    assert (mixed["prevStation"], mixed["nextStation"]) == ("천호", None)
    run(services, (HANAM, "08:03"), (HANAM, "08:09"))
    (same,) = await down(client, "강동")
    assert same["nextStation"] == "길동"


@pytest.mark.parametrize("destination", [None, "모르는곳"])
def test_unknown_destination_is_never_added(destination):
    def train(name):
        return Train(destination=name, remaining_sec=60, message="", is_last=False,
                     is_express=False)  # fmt: skip

    known = {"하남검단산", "마천"}
    found = uncovered(
        [train("하남검단산")],
        [train(destination), train("마천")],
        lambda a, b: a == b and a in known,
    )
    assert [t.destination for t in found] == ["마천"]
