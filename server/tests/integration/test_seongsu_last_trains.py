"""성수역 막차(2026-12-23 00:27~01:01 실제 기록): 계속 달리는 막차는 보이고 끝나는 열차는 뺀다.

2호선 본선은 성수에서 번호를 바꾸고 계속 달린다. 막차 무렵에는 10~14분 늦어서 도착 시각만으로는
이어지는 출발을 찾지 못하고, 아직 탈 수 있는 막차를 끝나는 열차로 보고 뺐다.
기록 파일에는 성수 응답(53번)과 그날 밤 성수에서 시작하거나 끝나는 본선 운행이 있다.
"""

import json
import re
from datetime import datetime, timedelta
from urllib.parse import quote

import httpx
import pytest

from app.clients.endpoints import SEOUL_OPENAPI_BASE, SEOUL_REALTIME_BASE
from app.core.clock import KST
from app.services.trips import TripsData
from tests.helpers import FIXTURES_DIR, fixture_response

RECORD = json.loads(
    (FIXTURES_DIR / "seongsu_last_trains_20261223.json").read_text(encoding="utf-8")
)
# 운행표: 7496 → 2518, 8505 → 2525, 8509 → 2527, 8502 → 2520. 실제로도 그 번호로 떠났다.
KEEP_RUNNING = {"7496", "8505", "8509", "8502"}
END_HERE = {"6494", "6506", "6508", "6513"}


@pytest.fixture(autouse=True)
def that_night(respx_mock, services):
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=fixture_response("seoul_timetable_nodata.json")
    )
    services.measured.replace_trips(TripsData.from_artifact(RECORD["trips"]))


async def shown_numbers(services, respx_mock, clock, at: datetime, rows: list[dict]) -> set[str]:
    clock.set(at.timestamp())
    body = {
        "errorMessage": {"status": 200, "code": "INFO-000", "total": len(rows)},
        "realtimeArrivalList": rows,
    }
    respx_mock.get(
        url__regex=re.escape(SEOUL_REALTIME_BASE) + ".*/" + re.escape(quote("성수")) + "$"
    ).mock(return_value=httpx.Response(200, json=body))
    # 요청 수 제한에 걸리지 않게 서비스를 바로 부른다
    answer, _ = await services.arrivals.get_arrivals("성수", "2호선")
    return {t.train_no for g in answer.groups for t in g.trains}


async def test_last_trains_stay_until_they_leave(services, respx_mock, clock):
    seen: set[str] = set()
    for poll in RECORD["polls"]:
        at = datetime.fromisoformat(poll["at"])
        shown = await shown_numbers(services, respx_mock, clock, at, poll["rows"])
        came = {r["btrainNo"] for r in poll["rows"] if r["bstatnNm"] == "성수"}
        assert shown & came == came & KEEP_RUNNING, poll["at"]
        seen |= came
    assert seen == KEEP_RUNNING | END_HERE  # 기록에 여덟 대가 모두 있다


def coming(no: str, direction: str, made: datetime) -> dict:
    """5분 뒤 성수에 닿는 본선 열차 한 줄."""
    towards = "건대입구" if direction == "내선" else "뚝섬"
    row = {"trainLineNm": f"성수행 - {towards}방면", "updnLine": direction, "btrainNo": no}
    return (
        RECORD["polls"][0]["rows"][0]
        | row
        | {
            "recptnDt": f"{made:%Y-%m-%d %H:%M:%S}",
            "barvlDt": "300",
            "arvlMsg2": "5분 후",
        }
    )


def arrivals_at_seongsu() -> list[tuple[int, str, str]]:
    """운행표에서 성수에 끝나는 본선 운행의 (도착 초, 방향, 번호)."""
    trips = RECORD["trips"]
    seongsu = trips["stations"].index("성수")
    return sorted(
        (trip[5][-2], p["direction"], trip[0])
        for p in trips["day_types"]["1"]
        if p["stops"][-1] == seongsu
        for trip in p["trips"]
    )


@pytest.mark.parametrize("late_min", [0, 6, 12])
async def test_daytime_trains_are_all_shown(services, respx_mock, clock, late_min):
    # 낮에는 늦어도 모두 보인다(2026-11-16 실제 기록에서 낮 열차는 12분까지 늦었다).
    midnight = datetime(2026, 12, 22, tzinfo=KST)
    day = [r for r in arrivals_at_seongsu() if 6 * 3600 <= r[0] <= 22 * 3600]
    assert len(day) > 400
    for secs, direction, no in day[::7]:
        at = midnight + timedelta(seconds=secs, minutes=late_min - 5)
        live = "3" + no[1:]  # 실시간 번호는 앞자리만 다르다
        shown = await shown_numbers(services, respx_mock, clock, at, [coming(live, direction, at)])
        assert shown == {live}, (at, no)


@pytest.mark.parametrize("late_min", [0, 6, 12])
async def test_daytime_trains_going_to_the_depot_are_dropped(services, respx_mock, clock, late_min):
    # 성수에서 끝나는 운행은 실시간 번호가 6으로 시작한다. 낮에는 다른 열차가 곧 떠나므로 운행표의
    # 간격으로는 가를 수 없다. 2102는 09:32에 닿고 09:36에 떠나는 것은 다음 열차다(12-18~22 기록).
    ends = {r[2]: r for r in arrivals_at_seongsu()}
    for no in ("2102", "2109", "2422"):  # 시각 순서대로(응답을 잠깐 기억한다)
        secs, direction, _ = ends[no]
        at = datetime(2026, 12, 22, tzinfo=KST) + timedelta(seconds=secs, minutes=late_min - 5)
        rows = [coming("6" + no[1:], direction, at)]
        assert await shown_numbers(services, respx_mock, clock, at, rows) == set(), no


async def test_depot_train_shows_when_it_starts_its_last_lap(services, respx_mock, clock):
    # 6422는 21:11에 성수에서 끝나지만, 19:42에 성수를 떠나 한 바퀴를 도는 동안은 탈 수 있다.
    at = datetime(2026, 12, 22, 19, 38, tzinfo=KST)
    rows = [coming("6422", "내선", at)]
    assert await shown_numbers(services, respx_mock, clock, at, rows) == {"6422"}
