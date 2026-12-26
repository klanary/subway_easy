"""실시간 위치 받기(설계 2026-11-22 열차 위치 도착 계산 §4): 노선별 20초 캐시, 실패는 빈 목록."""

from datetime import datetime, timedelta

import httpx
import pytest

from app.clients.endpoints import SEOUL_REALTIME_BASE
from app.core.clock import KST
from app.services.position_service import TrainPosition

NOW = datetime(2026, 11, 3, 8, 0, 0, tzinfo=KST)  # conftest의 시계와 같은 시각


def row(**kw):
    base = {
        "subwayId": "1002",
        "statnId": "1002000201",
        "statnNm": "시청",
        "trainNo": "2155",
        "updnLine": "0",
        "trainSttus": "1",
        "directAt": "0",
        "statnTid": "1002000211",
        "statnTnm": "성수",
        "lstcarAt": "0",
        "recptnDt": (NOW - timedelta(seconds=10)).strftime("%Y-%m-%d %H:%M:%S"),
    }
    base.update(kw)
    return base


def answer(respx_mock, rows=None, *, status=200, code="INFO-000"):
    if status != 200:
        response = httpx.Response(status)
    elif code == "INFO-200":
        response = httpx.Response(200, json={"status": 500, "code": "INFO-200", "message": "없음"})
    else:
        body = {"errorMessage": {"status": 200, "code": code}, "realtimePositionList": rows or []}
        response = httpx.Response(200, json=body)
    return respx_mock.get(url__regex=r".*/realtimePosition/0/200/.*").mock(return_value=response)


@pytest.fixture
def positions(services):
    return services.positions


async def test_parses_rows_into_positions(positions, respx_mock):
    answer(respx_mock, [row()])
    (got,) = await positions.positions("2호선")
    assert got == TrainPosition(
        line="2호선",
        direction="내선",
        train_no="2155",
        station_id="시청",
        status=1,
        seen_at=NOW - timedelta(seconds=10),
        dest_name="성수",
        express=False,
    )


@pytest.mark.parametrize(("raw", "name"), [("성수종착", "성수"), ("신도림지선", "신도림")])
async def test_line_2_destination_is_read_as_a_station(positions, respx_mock, raw, name):
    answer(respx_mock, [row(statnTnm=raw)])
    (got,) = await positions.positions("2호선")
    assert got.dest_name == name


async def test_itx_counts_as_express(positions, respx_mock):
    answer(respx_mock, [row(directAt="9")])
    (got,) = await positions.positions("2호선")
    assert got.express is True


async def test_stale_and_unknown_rows_dropped(positions, respx_mock):
    old = (NOW - timedelta(seconds=601)).strftime("%Y-%m-%d %H:%M:%S")
    answer(respx_mock, [row(recptnDt=old), row(statnNm="없는역", trainNo="9")])
    assert await positions.positions("2호선") == []


async def test_future_seen_at_becomes_now(positions, respx_mock):
    future = (NOW + timedelta(seconds=120)).strftime("%Y-%m-%d %H:%M:%S")
    answer(respx_mock, [row(recptnDt=future)])
    (got,) = await positions.positions("2호선")
    assert got.seen_at == NOW


async def test_no_data_and_errors_give_empty_list(positions, respx_mock, clock):
    answer(respx_mock, code="INFO-200")
    assert await positions.positions("2호선") == []
    clock.advance(21)
    answer(respx_mock, status=500)
    assert await positions.positions("2호선") == []


async def test_cached_for_20_seconds(positions, respx_mock, clock):
    route = answer(respx_mock, [row()])
    await positions.positions("2호선")
    clock.advance(19)
    await positions.positions("2호선")
    assert route.call_count == 1
    clock.advance(2)
    await positions.positions("2호선")
    assert route.call_count == 2
    assert SEOUL_REALTIME_BASE in str(route.calls.last.request.url)


def test_default_enabled_lines_match_eval():
    """켜는 노선은 [지금] 재생 평가에서 문구 어림보다 나았던 노선과 같다.

    [시각 선택]은 아무 노선도 켜지 않는다.
    """
    import json
    import re
    from pathlib import Path

    from app.core.config import Settings

    doc = (Path(__file__).parents[3] / "docs/ml/2026-12-25-now-eval.md").read_text(encoding="utf-8")
    suggested = json.loads(re.search(r"position_now_lines = (\[.*\])", doc).group(1))
    defaults = Settings(_env_file=None)
    assert defaults.position_now_lines == suggested
    assert defaults.position_at_lines == []


def at(sec):
    return (NOW + timedelta(seconds=sec)).strftime("%Y-%m-%d %H:%M:%S")


async def seen_after(positions, respx_mock, line, looks, clock):
    """(몇 초 뒤, 행)을 차례로 받았을 때 마지막에 본 seen_at이 처음 시각에서 몇 초인가."""
    passed = 0
    for sec, fields in looks:
        clock.advance(sec - passed)
        passed = sec
        answer(respx_mock, [row(recptnDt=at(sec), **fields)])
        (got,) = await positions.positions(line)
    return (got.seen_at - NOW).total_seconds()


async def test_same_state_keeps_the_first_time(positions, respx_mock, clock):
    """같은 역·상태인데 시각만 새로 찍혀 와도 처음 본 때를 쓴다.

    2026-12-24 판교: 앞 역을 떠난 열차의 도착 예상이 23초마다 23초씩 뒤로 밀렸다.
    """
    left = {"trainSttus": "2"}
    looks = [(0, left), (25, left), (50, left)]
    assert await seen_after(positions, respx_mock, "2호선", looks, clock) == 0


async def test_new_state_starts_a_new_time(positions, respx_mock, clock):
    looks = [(0, {"trainSttus": "1"}), (25, {"trainSttus": "2"})]
    assert await seen_after(positions, respx_mock, "2호선", looks, clock) == 25


async def test_held_train_is_not_shown_as_arriving(positions, respx_mock, clock):
    """7분 넘게 같은 상태면 서 있는 열차다. 처음 본 때로 세면 곧 온다고 잘못 보인다."""
    left = {"trainSttus": "2"}
    looks = [(sec, left) for sec in range(0, 451, 30)]
    assert await seen_after(positions, respx_mock, "2호선", looks, clock) == 450


async def test_long_run_between_stations_is_not_held(positions, respx_mock, clock):
    """청계산입구 → 판교는 떠난 상태가 5분 반까지 이어진다(2026-12-23 원본 응답)."""
    left = {"trainSttus": "2"}
    looks = [(sec, left) for sec in range(0, 331, 30)]
    assert await seen_after(positions, respx_mock, "2호선", looks, clock) == 0


async def test_long_unseen_train_is_a_new_sight(positions, respx_mock, clock):
    looks = [(0, {}), (200, {})]
    assert await seen_after(positions, respx_mock, "2호선", looks, clock) == 200


async def test_first_sight_on_a_refreshing_line(positions, respx_mock, clock):
    """신분당선은 시각이 늘 새로 찍혀, 처음 보는 열차는 평소 지난 만큼(30초) 앞당긴다."""
    sinbundang = {"statnNm": "판교", "statnTnm": "광교", "updnLine": "1"}
    looks = [(0, {**sinbundang, "trainSttus": "2"})]
    assert await seen_after(positions, respx_mock, "신분당선", looks, clock) == -30


async def test_change_seen_between_two_looks(positions, respx_mock, clock):
    """방금 전 다른 상태였던 열차는 상태가 막 바뀐 것이라 앞당기지 않는다."""
    sinbundang = {"statnNm": "판교", "statnTnm": "광교", "updnLine": "1"}
    looks = [(0, {**sinbundang, "trainSttus": "1"}), (21, {**sinbundang, "trainSttus": "2"})]
    assert await seen_after(positions, respx_mock, "신분당선", looks, clock) == 21


class Stop(Exception):
    """시험에서 지켜보기를 끝낸다."""


def sleeper(clock, times):
    """`times`번 쉬고 나면 끝낸다. 쉰 초를 모은다."""
    slept = []

    async def sleep(sec):
        slept.append(sec)
        if len(slept) == times:
            raise Stop
        clock.advance(sec)

    return sleep, slept


async def test_watch_knows_when_an_unasked_train_left(positions, respx_mock, clock):
    """아무도 묻지 않아도 지켜봐서, 처음 묻는 사람에게도 떠난 때부터 센다.

    2026-12-24 정자 하행: 서버가 처음 본 열차의 도착이 2분 24초 늦게 보였다.
    """
    left = {"statnNm": "청계산입구", "statnTnm": "광교", "updnLine": "1", "trainSttus": "2"}

    def fresh(request):
        now = datetime.fromtimestamp(clock(), KST).strftime("%Y-%m-%d %H:%M:%S")
        body = {
            "errorMessage": {"status": 200, "code": "INFO-000"},
            "realtimePositionList": [row(recptnDt=now, **left)],
        }
        return httpx.Response(200, json=body)

    respx_mock.get(url__regex=r".*/realtimePosition/.*").mock(side_effect=fresh)
    sleep, slept = sleeper(clock, 7)
    with pytest.raises(Stop):
        await positions.watch(["신분당선"], sleep=sleep)
    (got,) = await positions.positions("신분당선")
    age = (datetime.fromtimestamp(clock(), KST) - got.seen_at).total_seconds()
    assert age == sum(slept[:-1]) + 30


async def test_watch_rests_at_night(positions, respx_mock, clock):
    route = answer(respx_mock, [row()])
    clock.advance(18 * 3600)  # 08시 → 다음 날 02시
    sleep, _ = sleeper(clock, 3)
    with pytest.raises(Stop):
        await positions.watch(["신분당선"], sleep=sleep)
    assert route.call_count == 0


async def test_watch_survives_errors(positions, monkeypatch, clock):
    calls = []

    async def broken(line):
        calls.append(line)
        raise RuntimeError("뜻밖의 오류")

    monkeypatch.setattr(positions, "positions", broken)
    sleep, _ = sleeper(clock, 3)
    with pytest.raises(Stop):
        await positions.watch(["신분당선"], sleep=sleep)
    assert len(calls) == 3
