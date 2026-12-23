"""실시간 도착 API. 서울시 샘플은 공식 샘플 키로 받은 '서울'역의 실제 응답이다(4개 호선, 5행)."""

import asyncio
from datetime import datetime
from urllib.parse import quote

import httpx
import pytest

from app.clients.endpoints import SEOUL_OPENAPI_BASE, SEOUL_REALTIME_BASE
from app.core.clock import KST
from tests.helpers import fixture_response, load_fixture, quota_exceeded_response
from tests.position_helpers import NOW, timetable_body

ARRIVALS = "/v1/stations/{}/arrivals"
SAMPLE = "seoul_realtime_sample_seoul.json"
SEOUL_LINES = {"1호선", "4호선", "경의중앙선", "공항철도"}


@pytest.fixture(autouse=True)
def at_sample_time(clock):
    """샘플 첫 항목이 만들어진 10초 뒤로 시계를 맞춘다."""
    first = load_fixture(SAMPLE)[1]["realtimeArrivalList"][0]["recptnDt"]
    generated = datetime.strptime(first, "%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
    clock.set(generated.timestamp() + 10)


@pytest.fixture(autouse=True)
def no_timetable(respx_mock):
    """기본은 시간표 데이터 없음. 같은 이름(seoul_timetable)으로 다시 등록하면 바뀐다."""
    return respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE, name="seoul_timetable").mock(
        return_value=fixture_response("seoul_timetable_nodata.json")
    )


async def test_groups_and_trains(client, seoul):
    seoul(SAMPLE)
    r = await client.get(ARRIVALS.format("서울"))
    body = r.json()
    assert r.status_code == 200 and body["stale"] is False
    assert body["stationId"] == "서울" and body["updatedAt"].endswith("+09:00")
    assert body["groups"] and {g["line"] for g in body["groups"]} <= SEOUL_LINES
    for g in body["groups"]:
        secs = [t["remainingSec"] for t in g["trains"]]
        assert len(secs) <= 2 and secs == sorted(secs, key=lambda s: (s is None, s or 0))
        assert set(g) == {
            "line",
            "direction",
            "towards",
            "trains",
            "source",
            "prevStation",
            "nextStation",
        }
    train = body["groups"][0]["trains"][0]
    assert {"destination", "remainingSec", "message", "isLast", "isExpress", "trainNo"} <= set(
        train
    )


async def test_station_name_with_suffix_also_works(client, seoul):
    seoul(SAMPLE)
    assert (await client.get(ARRIVALS.format("서울역"))).json()["stationId"] == "서울"


async def test_filter_by_line_and_towards(client, seoul):
    seoul(SAMPLE)
    first = (await client.get(ARRIVALS.format("서울"))).json()["groups"][0]
    params = {"line": first["line"], "towards": first["towards"]}
    groups = (await client.get(ARRIVALS.format("서울"), params=params)).json()["groups"]
    assert groups
    assert all((g["line"], g["towards"]) == (first["line"], first["towards"]) for g in groups)


async def test_nodata_returns_empty_groups(client, seoul):
    seoul("seoul_realtime_nodata.json")
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 200 and r.json()["groups"] == []


async def test_seoul_quota_error_in_200_body(client, respx_mock, services):
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(return_value=quota_exceeded_response())
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert not services.quotas["seoulRealtime"].can_call()


async def test_flat_error_body_is_upstream_error(client, seoul):
    """서울시는 오류도 HTTP 200으로 주고, errorMessage 없이 code가 바로 온다(실제 샘플)."""
    seoul("seoul_realtime_sample_error.json")
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 502 and r.json()["error"]["code"] == "UPSTREAM_ERROR"


async def test_unknown_station_404_without_call(client, respx_mock):
    r = await client.get(ARRIVALS.format("없는역"))
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert not respx_mock.calls


async def test_cached_for_20_seconds(client, seoul, clock):
    route = seoul(SAMPLE)

    def base_calls():  # 서울역은 GTX-A를 "서울역"으로 따로 묻는다. "서울" 조회만 센다.
        return sum(str(c.request.url).endswith("/" + quote("서울")) for c in route.calls)

    await client.get(ARRIVALS.format("서울"))
    clock.advance(19)
    await client.get(ARRIVALS.format("서울"))
    assert base_calls() == 1
    clock.advance(2)
    await client.get(ARRIVALS.format("서울"))
    assert base_calls() == 2


async def test_stale_after_failure(client, respx_mock, clock):
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        side_effect=[fixture_response(SAMPLE)] + [httpx.Response(500)] * 8
    )
    first = (await client.get(ARRIVALS.format("서울"))).json()
    clock.advance(21)
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 200 and r.json()["stale"] is True
    keys = [(g["line"], g["towards"]) for g in r.json()["groups"]]
    assert keys == [(g["line"], g["towards"]) for g in first["groups"]]


async def test_502_without_cache(client, respx_mock):
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        side_effect=[httpx.Response(500), httpx.Response(500)]
    )
    assert (await client.get(ARRIVALS.format("서울"))).json()["error"]["code"] == "UPSTREAM_ERROR"


async def test_departed_train_excluded(client, seoul):
    """샘플에는 이미 떠난 열차("서울 출발")가 실제로 들어 있다."""
    assert any(i["arvlMsg2"] == "서울 출발" for i in load_fixture(SAMPLE)[1]["realtimeArrivalList"])
    seoul(SAMPLE)
    groups = (await client.get(ARRIVALS.format("서울"))).json()["groups"]
    assert all(t["message"] != "서울 출발" for g in groups for t in g["trains"])


async def test_unknown_subway_id_is_skipped(client, respx_mock):
    def unknown_first(body):
        body["realtimeArrivalList"][0]["subwayId"] = "9999"

    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response(SAMPLE, unknown_first)
    )
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 200 and {g["line"] for g in r.json()["groups"]} <= SEOUL_LINES


async def test_separate_station_keeps_only_own_lines(sample_client, respx_mock):
    def as_yangpyeong(body):  # 같은 이름의 두 역(5호선·경의중앙선) 열차가 섞인 응답을 만든다
        for i, item in enumerate(body["realtimeArrivalList"]):
            item["subwayId"] = "1005" if i % 2 == 0 else "1063"
            item["statnNm"] = "양평"  # 실제 응답은 조회한 이름을 역 이름으로 준다
            item["arvlMsg2"] = "전역 도착"

    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response(SAMPLE, as_yangpyeong)
    )
    groups = (await sample_client.get(ARRIVALS.format("양평"))).json()["groups"]
    assert groups and {g["line"] for g in groups} == {"5호선"}


# --- 실시간이 없으면 시간표로 대신한다(재설계 스펙 5.1) ---

CITYHALL_TIME = datetime(2026, 11, 12, 16, 46, 50, tzinfo=KST)  # 시청 샘플을 받은 시각(목)


async def test_realtime_groups_marked(client, seoul):
    seoul(SAMPLE)
    groups = (await client.get(ARRIVALS.format("서울"))).json()["groups"]
    assert {g["source"] for g in groups} == {"realtime"}


async def test_no_realtime_falls_back_to_timetable(client, seoul, timetable_mock, clock):
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    groups = (await client.get(ARRIVALS.format("영등포구청"))).json()["groups"]
    assert {(g["line"], g["direction"]) for g in groups} == {
        ("2호선", "내선"),
        ("2호선", "외선"),
        ("5호선", "상행"),
        ("5호선", "하행"),
    }
    assert {g["source"] for g in groups} == {"timetable"}
    assert all(1 <= len(g["trains"]) <= 2 and g["towards"] is None for g in groups)
    train = groups[0]["trains"][0]
    assert train["remainingSec"] >= 0 and train["destination"] == "방화"


async def test_missing_direction_only_is_filled(client, seoul, timetable_mock, clock, respx_mock):
    clock.set(CITYHALL_TIME.timestamp())

    def keep_up(body):
        body["realtimeArrivalList"] = [
            x for x in body["realtimeArrivalList"] if x["updnLine"] in ("상행", "외선")
        ]

    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response("seoul_realtime_cityhall.json", keep_up)
    )
    groups = (await client.get(ARRIVALS.format("시청"))).json()["groups"]
    assert {(g["line"], g["direction"], g["source"]) for g in groups} == {
        ("1호선", "상행", "realtime"),
        ("1호선", "하행", "timetable"),
        ("2호선", "외선", "realtime"),
        ("2호선", "내선", "timetable"),
    }


async def test_line_missing_from_the_master_is_filled(client, seoul, timetable_mock, clock):
    """역사마스터에 없던 호선(까치산 2호선)도 실시간이 없으면 시간표로 채운다(2026-12-19)."""
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    groups = (await client.get(ARRIVALS.format("까치산"))).json()["groups"]
    assert {(g["line"], g["direction"], g["source"]) for g in groups} == {
        ("2호선", "내선", "timetable"),
        ("2호선", "외선", "timetable"),
        ("5호선", "상행", "timetable"),
        ("5호선", "하행", "timetable"),
    }


async def test_non_seoul_line_is_none(client, seoul, timetable_mock, clock):
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    groups = (await client.get(ARRIVALS.format("계양"))).json()["groups"]
    none = [g for g in groups if g["source"] == "none"]
    assert [(g["line"], g["direction"], g["trains"]) for g in none] == [("인천1호선", None, [])]


async def test_timetable_failure_keeps_realtime(client, seoul, clock, respx_mock):
    clock.set(CITYHALL_TIME.timestamp())
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response(
            "seoul_realtime_cityhall.json",
            lambda b: b.update(
                realtimeArrivalList=[
                    x for x in b["realtimeArrivalList"] if x["updnLine"] in ("상행", "외선")
                ]
            ),
        )
    )
    tt = respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE, name="seoul_timetable").mock(
        return_value=httpx.Response(500)
    )
    r = await client.get(ARRIVALS.format("시청"))
    assert r.status_code == 200 and {g["source"] for g in r.json()["groups"]} == {"realtime"}
    assert tt.called


# --- 리뷰 Important 2·3: 세션이 묻는 방면에도 시간표 대체, 느린 시간표 API ---


async def test_towards_filter_keeps_timetable_group_of_that_direction(
    client, seoul, timetable_mock, clock
):
    """세션은 line·towards로 묻는다. 실시간이 없으면 그 방면 쪽 방향의 시간표 그룹을 준다."""
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    params = {"line": "5호선", "towards": "영등포시장"}
    groups = (await client.get(ARRIVALS.format("영등포구청"), params=params)).json()["groups"]
    assert [(g["line"], g["direction"], g["source"]) for g in groups] == [
        ("5호선", "하행", "timetable")
    ]


async def test_line_filter_applies_before_timetable_fill(client, seoul, timetable_mock, clock):
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    await client.get(ARRIVALS.format("영등포구청"), params={"line": "5호선"})
    urls = [str(c.request.url) for c in timetable_mock.calls]
    assert urls and all("/2524/" in u for u in urls)  # 2호선(0236) 시간표는 묻지 않는다


async def test_timetable_failure_is_not_retried_every_request(client, seoul, clock, respx_mock):
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    tt = respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE, name="seoul_timetable").mock(
        return_value=httpx.Response(500)
    )
    await client.get(ARRIVALS.format("영등포구청"), params={"line": "5호선"})
    first = tt.call_count
    await client.get(ARRIVALS.format("영등포구청"), params={"line": "5호선"})
    assert first > 0 and tt.call_count == first  # 실패는 잠시 기억해 다시 부르지 않는다


async def test_slow_timetable_failure_is_remembered_too(
    client, seoul, clock, respx_mock, monkeypatch
):
    """기다리다 포기한 뒤에 온 실패도 기억한다. 아니면 요청마다 상한(3초)까지 다시 기다린다."""
    monkeypatch.setattr("app.services.arrival_service.FILL_BUDGET_SEC", 0.02)
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")

    async def slow_failure(request):
        await asyncio.sleep(0.1)
        return httpx.Response(500)

    tt = respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE, name="seoul_timetable").mock(
        side_effect=slow_failure
    )
    await client.get(ARRIVALS.format("영등포구청"), params={"line": "5호선"})
    await asyncio.sleep(0.5)  # 포기한 호출(재시도 포함)이 뒤에서 끝난다
    first = tt.call_count
    await client.get(ARRIVALS.format("영등포구청"), params={"line": "5호선"})
    await asyncio.sleep(0.5)  # 새 호출이 있었다면 그것도 끝나야 세어진다
    assert first > 0 and tt.call_count == first


async def test_old_timetable_is_used_while_the_api_keeps_failing(
    client, seoul, timetable_mock, clock
):
    """하루가 지나 다시 받다가 실패하면 받아 둔 것을 쓴다. 실패를 기억하는 동안에도 그대로다."""
    clock.set(CITYHALL_TIME.timestamp())
    seoul("seoul_realtime_nodata.json")
    params = {"line": "5호선"}

    async def sources():
        body = (await client.get(ARRIVALS.format("영등포구청"), params=params)).json()
        return {g["source"] for g in body["groups"]}

    assert await sources() == {"timetable"}
    clock.set(CITYHALL_TIME.timestamp() + 86_500)  # 다음 날(금, 같은 평일 시간표)
    timetable_mock.mock(return_value=httpx.Response(500))
    assert [await sources() for _ in range(3)] == [{"timetable"}] * 3


async def test_meaningless_destination_is_dropped(client, seoul, respx_mock):
    """서울시가 밤에 행선지를 "-2"로 줄 때가 있다(2026-11-13 경복궁). 글자 없는 행선지는 비운다."""

    def broken(body):
        for x in body["realtimeArrivalList"]:
            x["trainLineNm"] = "-2행 - 종각방면"
            x["bstatnNm"] = "-2"

    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response(SAMPLE, broken)
    )
    groups = (await client.get(ARRIVALS.format("서울"))).json()["groups"]
    assert groups and all(t["destination"] is None for g in groups for t in g["trains"])


async def test_arrivals_fill_uses_measured_group_source(client, seoul, respx_mock, measured_loaded):
    # 실시간이 없는 신분당선 방향은 실측으로 채우고 출처를 measured로 표시한다.
    seoul("seoul_realtime_nodata.json")
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=fixture_response("seoul_timetable_nodata.json")
    )
    body = (await client.get("/v1/stations/강남/arrivals", params={"line": "신분당선"})).json()
    sources = {g["direction"]: g["source"] for g in body["groups"]}
    assert sources == {"상행": "measured", "하행": "measured"}


async def test_groups_carry_neighbors_and_train_position(
    client, seoul, timetable_mock, clock, respx_mock
):
    """역 시트의 이전역·현재역·다음역과 열차 위치(수동 검토 2026-11-22)."""
    clock.set(CITYHALL_TIME.timestamp())
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response("seoul_realtime_cityhall.json")
    )
    groups = (await client.get(ARRIVALS.format("시청"))).json()["groups"]
    by_dir = {(g["line"], g["direction"]): g for g in groups}
    up = by_dir[("1호선", "상행")]
    assert (up["prevStation"], up["nextStation"]) == ("서울역", "종각")
    assert up["trains"][0]["currentStation"]  # 실시간 열차는 지금 있는 역 이름이 온다
    down = by_dir[("1호선", "하행")]
    assert (down["prevStation"], down["nextStation"]) == ("종각", "서울역")
    outer = by_dir[("2호선", "외선")]
    assert (outer["prevStation"], outer["nextStation"]) == ("을지로입구", "충정로")


@pytest.mark.parametrize("answer", [httpx.Response(500), quota_exceeded_response()])
async def test_timetable_answers_while_the_live_api_is_down(client, respx_mock, clock, answer):
    clock.set(NOW.timestamp())
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(return_value=answer)
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(
        return_value=httpx.Response(200, json=timetable_body(["08:02:00", "08:11:00", "08:20:00"]))
    )
    r = await client.get(ARRIVALS.format("시청"), params={"line": "1호선"})
    assert r.status_code == 200 and r.json()["groups"]
    for group in r.json()["groups"]:
        assert group["source"] == "timetable"
        assert [t["remainingSec"] for t in group["trains"]] == [120, 660]


async def test_the_live_error_is_told_when_the_timetable_is_down_too(client, respx_mock):
    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(return_value=quota_exceeded_response())
    respx_mock.get(url__startswith=SEOUL_OPENAPI_BASE).mock(return_value=httpx.Response(500))
    r = await client.get(ARRIVALS.format("시청"))
    assert r.status_code == 503 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"


async def test_broken_rows_are_skipped(client, respx_mock):
    """서울시 목록에 빈 값이 섞여도 나머지 열차는 보인다."""

    def with_null(body):
        body["realtimeArrivalList"].insert(0, None)

    respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
        return_value=fixture_response(SAMPLE, with_null)
    )
    r = await client.get(ARRIVALS.format("서울"))
    assert r.status_code == 200 and any(g["trains"] for g in r.json()["groups"])


@pytest.mark.parametrize(
    "at", ["9999-12-31T23:59:59", "9999-12-31T23:59:59-12:00", "0001-01-01T00:00:00+14:00"]
)
async def test_far_dates_are_rejected(client, at):
    r = await client.get(ARRIVALS.format("서울"), params={"at": at})
    assert r.status_code == 400
