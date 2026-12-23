"""통학 알림의 도착 조회(`reachSec`): 걸어가서 탈 수 있는 열차가 나올 때까지 시간표로 잇는다.

방향마다 두 대만 주면 배차가 짧은 시간에는 두 대 모두 걸어가는 동안 떠난다. 앱은 맞출 열차를 찾지
못해 "지금 출발하세요"를 한 번도 울리지 못했다(2026-12-23 조사).
"""

import httpx
import pytest

from app.clients.endpoints import SEOUL_OPENAPI_BASE
from app.services.trips import TripsData
from tests.helpers import fixture_response
from tests.position_helpers import answer_arrivals, arrival, timetable_body

URL = "/v1/stations/{}/arrivals"
CITY_HALL = {"line": "1호선", "towards": "종각"}


def timetable(respx_mock, times, dests=("광운대",)):
    """시간표 열차들. 행선지는 `dests`를 차례로 되풀이한다."""
    body = timetable_body(times)
    rows = body["SearchSTNTimeTableByIDService"]["row"]
    for i, row in enumerate(rows):
        row["SUBWAYENAME"] = dests[i % len(dests)]
    return respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=httpx.Response(200, json=body)
    )


def live(sec, no):
    return arrival(barvl=str(sec), msg=f"{sec // 60}분 후", no=no)


def seconds(body):
    """기다리는 방면의 열차마다 (남은 초, 근거). 실시간은 만든 지 5초 지난 값이다."""
    assert len(body["groups"]) == 1
    return [(t["remainingSec"], t["basis"]) for t in body["groups"][0]["trains"]]


async def test_timetable_continues_until_a_train_can_be_caught(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(305, "0103")])
    # 08:05:30은 5분 뒤 오는 실시간 열차와 같은 열차다
    timetable(respx_mock, ["08:02:00", "08:05:30", "08:08:00", "08:11:00", "08:14:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [
        (120, "realtime"), (300, "realtime"), (480, "timetable"), (660, "timetable"),
    ]  # fmt: skip


async def test_live_trains_are_enough_when_one_can_be_caught(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(705, "0103")])
    timetable(respx_mock, ["08:05:00", "08:15:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [(120, "realtime"), (700, "realtime")]


async def test_a_third_live_train_is_kept_in_order(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(305, "0103"), live(665, "0105")])
    timetable(respx_mock, ["08:08:00", "08:11:30", "08:14:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [
        (120, "realtime"), (300, "realtime"), (480, "timetable"), (660, "realtime"),
    ]  # fmt: skip


async def test_without_reach_there_are_still_two_trains(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(305, "0103"), live(665, "0105")])
    timetable(respx_mock, ["08:08:00", "08:11:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL)
    assert seconds(r.json()) == [(120, "realtime"), (300, "realtime")]


async def test_direction_without_live_trains_reaches_too(client, respx_mock):
    answer_arrivals(respx_mock, [])
    timetable(respx_mock, ["08:02:00", "08:05:00", "08:08:00", "08:11:00", "08:14:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [(s, "timetable") for s in (120, 300, 480, 660)]


async def test_timetable_answers_while_the_live_api_is_down(client, respx_mock):
    respx_mock.get(url__regex=r".*/realtimeStationArrival/.*").mock(
        return_value=httpx.Response(503)
    )
    timetable(respx_mock, ["08:02:00", "08:11:00"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert r.status_code == 200
    assert seconds(r.json()) == [(120, "timetable"), (660, "timetable")]


async def test_broken_timetable_keeps_the_live_trains(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101"), live(305, "0103")])
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(return_value=httpx.Response(503))
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [(120, "realtime"), (300, "realtime")]


@pytest.mark.parametrize("live_rows", [True, False])
async def test_only_trains_of_the_waited_branch_are_added(client, services, respx_mock, live_rows):
    # 강동 하행은 마천행과 하남검단산행이 갈라진다. 둔촌동으로 가는 사람은 마천행만 탈 수 있다.
    stations = ["강동", "길동", "하남검단산", "둔촌동", "마천"]
    services.measured.replace_trips(
        TripsData.from_artifact(
            {
                "kind": "trips-server", "version": 1, "built_on": "2026-11-02",
                "stations": stations,
                "day_types": {"1": [
                    {"line": "5호선", "direction": "하행", "stops": stops,
                     "trips": [["5001", False, dest, 0, False, [0] * (2 * len(stops))]] * 50}
                    for stops, dest in (([0, 1, 2], "하남검단산"), ([0, 3, 4], "마천"))
                ]},
            }
        )
    )  # fmt: skip
    row = live(125, "5101") | {
        "subwayId": "1005", "updnLine": "하행", "trainLineNm": "마천행 - 길동방면",
        "statnNm": "강동", "bstatnNm": "마천",
    }  # fmt: skip
    answer_arrivals(respx_mock, [row] if live_rows else [])
    times = [f"08:{m:02d}:00" for m in range(2, 20, 3)]  # 08:02 마천, 08:05 하남, 08:08 마천 …
    timetable(respx_mock, times, dests=("마천", "하남검단산"))
    params = {"line": "5호선", "towards": "둔촌동", "reachSec": 600}
    body = (await client.get(URL.format("강동"), params=params)).json()
    assert [t["destination"] for t in body["groups"][0]["trains"]] == ["마천"] * 3
    assert [s for s, _ in seconds(body)] == [120, 480, 840]


@pytest.mark.parametrize("value", ["-1", "abc", "99999"])
async def test_bad_reach_is_rejected(client, respx_mock, value):
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=fixture_response("seoul_timetable_nodata.json")
    )
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": value})
    assert r.status_code == 400


async def test_lines_without_live_data_stay_empty(client, respx_mock):
    # 방면 없이 물으면 비서울 노선(인천1호선)의 빈 묶음도 함께 온다
    answer_arrivals(respx_mock, [])
    timetable(respx_mock, ["08:11:00"])
    r = await client.get(URL.format("계양"), params={"reachSec": 600})
    assert r.status_code == 200
    assert [g["trains"] for g in r.json()["groups"] if g["source"] == "none"] == [[]]


async def test_a_train_running_a_little_early_is_not_shown_twice(client, respx_mock):
    # 2026-12-23 정자: 위치로는 0초, 시간표로는 107초 뒤인 광교행. 배차가 10분이면 같은 열차다.
    answer_arrivals(respx_mock, [live(125, "0101")])
    timetable(respx_mock, ["08:03:47", "08:13:47", "08:23:47"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [(120, "realtime"), (827, "timetable")]


async def test_a_close_follower_is_kept_when_trains_run_often(client, respx_mock):
    # 배차 2분에서 107초 뒤 열차는 다음 열차다
    answer_arrivals(respx_mock, [live(125, "0101")])
    timetable(respx_mock, ["08:03:47", "08:05:47", "08:07:47"])
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 300})
    assert seconds(r.json()) == [(120, "realtime"), (227, "timetable"), (347, "timetable")]


async def test_a_train_to_elsewhere_is_never_the_same_train(client, respx_mock):
    answer_arrivals(respx_mock, [live(125, "0101")])
    timetable(respx_mock, ["08:03:47", "08:13:47"], dests=("의정부", "광운대"))
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert [s for s, _ in seconds(r.json())] == [120, 227, 827]


async def test_a_late_train_is_matched_by_its_number(client, respx_mock):
    # 세 번째 열차 0105가 4분 늦는다. 시간표의 08:07 열차가 바로 그 열차다.
    answer_arrivals(respx_mock, [live(125, "0101"), live(245, "0103"), live(665, "0105")])
    route = timetable(respx_mock, ["08:07:00", "08:17:00"])
    body = route.return_value.json()
    for row, no in zip(body["SearchSTNTimeTableByIDService"]["row"], ("0105", "0107"), strict=True):
        row["TRAIN_NO"] = no
    route.mock(return_value=httpx.Response(200, json=body))
    r = await client.get(URL.format("시청"), params=CITY_HALL | {"reachSec": 600})
    assert seconds(r.json()) == [(120, "realtime"), (240, "realtime"), (660, "realtime")]
