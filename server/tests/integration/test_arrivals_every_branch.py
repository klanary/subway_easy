"""갈라지는 방향은 행선지마다 한 대씩 보인다(2026-12-25). 전 역의 답은 test_replay.py가 본다."""

from datetime import date

import pytest

from app.models.schemas import Train
from app.services.every_branch import uncovered
from app.services.trips import DayTrips, Pattern, TripsData
from tests.position_helpers import answer_arrivals
from tests.timetable_helpers import secs

NAMES = ["군자", "강동", "길동", "상일동", "하남검단산", "둔촌동", "마천"]
HANAM = ["군자", "강동", "길동", "상일동", "하남검단산"]
SHORT = ["군자", "강동", "길동", "상일동"]
MACHEON = ["군자", "강동", "둔촌동", "마천"]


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
