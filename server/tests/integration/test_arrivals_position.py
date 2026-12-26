"""[지금]에 열차 위치와 운행표 합치기(설계 2026-11-22 §7): 켠 노선의 barvlDt 0 열차만 바꾼다."""

import asyncio
from datetime import datetime, timedelta

import httpx
import pytest

from app.core.clock import KST
from app.main import create_app
from app.services.measured import MeasuredData
from app.services.trips import TripsData

NOW = datetime(2026, 11, 3, 8, 0, 0, tzinfo=KST)  # conftest 시계(화요일)
STAMP = "%Y-%m-%d %H:%M:%S"
# 운행표: 서울 07:59, 시청 08:03, 종각 08:05 도착(운행일 0시부터 초). 30초씩 선다.
TIMES = [28_740, 28_770, 28_980, 29_010, 29_100, 29_130]


def run(no: str, later: int = 0) -> list:
    """`TIMES`보다 `later`초 늦은 광운대행 운행."""
    return [no, False, "광운대", 0, False, [t + later for t in TIMES]]


@pytest.fixture
def first_lines() -> list[str]:
    """서울시의 초 단위 시간보다 위치를 먼저 쓰는 노선."""
    return []


@pytest.fixture
def more_runs() -> list[list]:
    """K143(10분 앞)과 K145 말고 운행표에 더 있는 운행."""
    return []


@pytest.fixture
async def pos_client(test_settings, clock, first_lines, more_runs):
    lines = {"position_now_lines": ["1호선"], "position_first_lines": first_lines}
    app = create_app(test_settings.model_copy(update=lines), clock=clock)
    services = app.state.services
    services.measured.replace(
        MeasuredData.from_artifacts(
            {
                "kind": "b1-server", "version": 1, "as_of": "2026-11-02", "built_at": "",
                "modes": {}, "dests": [], "cells": {}, "scopes": {},
                "stations": {
                    "1호선|S1": {"station_id": "서울", "name": "서울"},
                    "1호선|S2": {"station_id": "시청", "name": "시청"},
                },
            },
            {"kind": "b2-server", "version": 1, "hops": {"1호선|0|S1|S2|0": 100}},
        )
    )  # fmt: skip
    services.measured.replace_trips(
        TripsData.from_artifact(
            {
                "kind": "trips-server", "version": 1, "built_on": "2026-11-02",
                "stations": ["서울", "시청", "종각"],
                "day_types": {"1": [{"line": "1호선", "direction": "상행", "stops": [0, 1, 2],
                                     "trips": sorted([run("K143", -600), run("K145"), *more_runs],
                                                     key=lambda r: r[5])}]},
            }
        )
    )  # fmt: skip
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


def position_row(no="0145"):
    return {
        "statnNm": "서울", "trainNo": no, "updnLine": "0", "trainSttus": "1", "directAt": "0",
        "statnTnm": "광운대", "recptnDt": (NOW - timedelta(seconds=10)).strftime(STAMP),
    }  # fmt: skip


def arrival(subway="1001", updn="상행", barvl="0", msg="[1]번째 전역 (서울)", no="0145"):
    return {
        "subwayId": subway, "updnLine": updn, "trainLineNm": "광운대행 - 종각방면",
        "statnNm": "시청", "btrainNo": no, "bstatnNm": "광운대",
        "recptnDt": (NOW - timedelta(seconds=5)).strftime(STAMP),
        "arvlMsg2": msg, "arvlMsg3": "서울", "barvlDt": barvl,
        "lstcarAt": "0", "btrainSttus": "일반",
    }  # fmt: skip


def answer_arrivals(respx_mock, items):
    body = {"errorMessage": {"status": 200, "code": "INFO-000"}, "realtimeArrivalList": items}
    return respx_mock.get(url__regex=r".*/realtimeStationArrival/.*").mock(
        return_value=httpx.Response(200, json=body)
    )


def answer_positions(respx_mock, rows=None, *, status=200, code="INFO-000"):
    if status != 200:
        response = httpx.Response(status)
    elif code == "INFO-200":
        response = httpx.Response(200, json={"status": 500, "code": "INFO-200"})
    else:
        body = {"errorMessage": {"status": 200, "code": code}, "realtimePositionList": rows or []}
        response = httpx.Response(200, json=body)
    return respx_mock.get(url__regex=r".*/realtimePosition/.*").mock(return_value=response)


def first_train(body, line, direction):
    group = next(g for g in body["groups"] if (g["line"], g["direction"]) == (line, direction))
    return group["trains"][0]


async def test_zero_barvl_train_uses_position(pos_client, respx_mock):
    """10초 전 서울 도착 + 서울 → 시청 100초면 90초지만, 운행표(180초 뒤)의 1분 전보다는 늦다."""
    answer_arrivals(respx_mock, [arrival()])
    answer_positions(respx_mock, [position_row()])
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["basis"], train["remainingSec"]) == ("position", 150)


@pytest.mark.parametrize(
    ("first_lines", "positions", "answer"),
    [
        ([], [position_row()], ("realtime", 195)),
        (["1호선"], [position_row()], ("position", 150)),
        (["1호선"], [], ("realtime", 195)),  # 위치를 모르면 서울시의 초를 쓴다
    ],
)
async def test_exact_seconds_give_way_only_on_chosen_lines(
    pos_client, respx_mock, positions, answer
):
    answer_arrivals(respx_mock, [arrival(barvl="200", msg="3분 후")])
    answer_positions(respx_mock, positions)
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["basis"], train["remainingSec"]) == answer


async def test_line_not_enabled_unchanged(pos_client, respx_mock):
    item = arrival(subway="1002", updn="내선", msg="[2]번째 전역 (충정로)")
    item["trainLineNm"], item["bstatnNm"] = "성수행 - 을지로입구방면", "성수"
    answer_arrivals(respx_mock, [item])
    route = answer_positions(respx_mock, [position_row()])
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "2호선", "내선"
    )
    # 위치 API는 부르지 않는다. "[2]번째 전역"도 열차가 있는 곳에서 셈한 시각이라 position이다.
    assert (train["basis"], train["remainingSec"]) == ("position", 240)
    assert route.call_count == 0


@pytest.mark.parametrize("outage", [{"code": "INFO-200"}, {"status": 500}])
async def test_position_outage_falls_back_to_the_timetable(pos_client, respx_mock, outage):
    """위치를 못 받으면 같은 번호의 운행표 시각으로 답한다."""
    answer_arrivals(respx_mock, [arrival()])
    answer_positions(respx_mock, **outage)
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["basis"], train["remainingSec"]) == ("timetable", 180)


async def test_unknown_train_keeps_the_message_estimate(pos_client, respx_mock):
    """위치도 운행표도 모르는 열차는 문구("[1]번째 전역")로 어림한다."""
    answer_arrivals(respx_mock, [arrival(no="0999")])
    answer_positions(respx_mock, [])
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["basis"], train["remainingSec"]) == ("position", 120)


async def test_direction_whose_trains_all_left_is_filled_from_the_timetable(pos_client, respx_mock):
    """위치 API가 그 열차를 다음 역에서 봤으면, 도착 API가 아직 "시청 도착"이라 해도 떠났다."""
    answer_arrivals(respx_mock, [{**arrival(msg="시청 도착", no="0143"), "arvlMsg3": "시청"}])
    answer_positions(respx_mock, [{**position_row("0143"), "statnNm": "종각"}])
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["trainNo"], train["basis"]) == ("K145", "timetable")


async def test_direction_whose_listed_trains_all_left_shows_the_train_on_its_way(
    pos_client, respx_mock
):
    answer_arrivals(respx_mock, [{**arrival(msg="시청 도착", no="0143"), "arvlMsg3": "시청"}])
    answer_positions(
        respx_mock, [{**position_row("0143"), "statnNm": "종각"}, position_row("0145")]
    )
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert (train["trainNo"], train["basis"]) == ("0145", "position")


async def test_train_the_arrivals_left_out_is_filled_from_its_position(pos_client, respx_mock):
    """2026-12-24 시청: 먼 청량리행만 와서, 그 앞에 오는 광운대행 세 대가 빠져 있었다."""
    answer_arrivals(respx_mock, [arrival(barvl="1500", msg="25분 후", no="0149")])
    answer_positions(respx_mock, [{**position_row("0145"), "lstcarAt": "1"}])
    body = (await pos_client.get("/v1/stations/시청/arrivals")).json()
    nearest, far = first_group(body, "1호선", "상행")["trains"]
    assert (nearest["trainNo"], nearest["basis"]) == ("0145", "position")
    assert (nearest["currentStation"], nearest["isLast"]) == ("서울역", True)
    assert far["trainNo"] == "0149"


@pytest.mark.parametrize(
    ("more_runs", "second"),
    [
        ([run("K161", 600)], "K161"),  # 서울을 08:09에 떠나 시청에 08:13
        ([run("K161", 1200)], "0149"),  # 0149보다 뒤에 온다
        ([run("K141", -180)], "0149"),  # 서울을 3분 전에 떠났어야 하는데 위치에 없다
    ],
)
async def test_train_yet_to_leave_its_first_station_comes_from_the_timetable(
    pos_client, respx_mock, second
):
    answer_arrivals(respx_mock, [arrival(), arrival(barvl="1100", msg="18분 후", no="0149")])
    answer_positions(respx_mock, [position_row()])
    body = (await pos_client.get("/v1/stations/시청/arrivals")).json()
    trains = first_group(body, "1호선", "상행")["trains"]
    assert [t["trainNo"] for t in trains] == ["0145", second]


async def test_only_asked_line_fetches_positions(pos_client, respx_mock):
    """line=2호선만 물으면 1호선 위치는 받지 않는다(최종 리뷰 사소한 것)."""
    item = arrival(subway="1002", updn="내선", msg="[2]번째 전역 (충정로)")
    item["trainLineNm"], item["bstatnNm"] = "성수행 - 을지로입구방면", "성수"
    answer_arrivals(respx_mock, [arrival(), item])
    route = answer_positions(respx_mock, [position_row()])
    await pos_client.get("/v1/stations/시청/arrivals", params={"line": "2호선"})
    assert route.call_count == 0


async def test_resorted_before_two_train_cut(pos_client, respx_mock):
    """위치 계산으로 앞당겨진 세 번째 열차도 보인다(자르기 전에 정렬)."""
    answer_arrivals(
        respx_mock,
        [
            arrival(msg="[1]번째 전역 (서울)", no="0145"),
            arrival(msg="[2]번째 전역 (남영)", no="0147"),
            arrival(msg="[3]번째 전역 (용산)", no="0149"),
        ],
    )
    late = position_row("0149")
    late["statnNm"], late["trainSttus"] = "시청", "0"  # 진입: 20초 뒤 도착
    answer_positions(respx_mock, [late])
    body = (await pos_client.get("/v1/stations/시청/arrivals")).json()
    trains = first_group(body, "1호선", "상행")["trains"]
    assert trains[0]["trainNo"] == "0149" and trains[0]["basis"] == "position"
    assert len(trains) == 2


@pytest.mark.parametrize(("age_sec", "basis"), [(240, "position"), (301, "timetable")])
async def test_now_uses_positions_up_to_five_minutes_old(pos_client, respx_mock, age_sec, basis):
    """[지금]은 5분 넘게 지난 위치를 쓰지 않는다."""
    answer_arrivals(respx_mock, [arrival()])
    old = position_row()
    old["recptnDt"] = (NOW - timedelta(seconds=age_sec)).strftime(STAMP)
    answer_positions(respx_mock, [old])
    train = first_train(
        (await pos_client.get("/v1/stations/시청/arrivals")).json(), "1호선", "상행"
    )
    assert train["basis"] == basis


async def test_long_same_state_still_uses_position(pos_client, respx_mock, clock):
    """방금 찍힌 위치면, 그 상태가 된 지 2분이 넘었어도 쓴다.

    2026-12-24 정자·판교: 앞 역을 떠난 지 2분이 넘은 신분당선 열차가 문구 어림으로 바뀌었다.
    """
    for sec in range(0, 151, 30):
        answer_arrivals(respx_mock, [arrival()])
        fresh = {**position_row(), "recptnDt": (NOW + timedelta(seconds=sec)).strftime(STAMP)}
        answer_positions(respx_mock, [fresh])
        body = (await pos_client.get("/v1/stations/시청/arrivals")).json()
        assert first_train(body, "1호선", "상행")["basis"] == "position", sec
        clock.advance(30)


def first_group(body, line, direction):
    return next(g for g in body["groups"] if (g["line"], g["direction"]) == (line, direction))


async def test_server_watches_lines_while_running(test_settings, clock, respx_mock):
    """서버가 떠 있는 동안 켠 노선의 위치를 스스로 받고, 꺼질 때 멈춘다."""
    route = answer_positions(respx_mock, [position_row()])
    app = create_app(
        test_settings.model_copy(update={"position_watch_lines": ["1호선"]}), clock=clock
    )
    async with app.router.lifespan_context(app):
        async with asyncio.timeout(5):
            while not route.call_count:
                await asyncio.sleep(0.01)
    assert not [t for t in asyncio.all_tasks() if t.get_name() == "position-watch"]
