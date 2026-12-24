"""GET /v1/stations/{id}/timetable (재설계 스펙 6). 모든 노선이 운행표로 답한다."""

from app.services.measured_store import MeasuredStore
from tests.timetable_helpers import add_departures

URL = "/v1/stations/{}/timetable"
FRIDAY_8 = "2026-11-13T08:00:00+09:00"
LINE_5 = {"line": "5호선", "direction": "상행", "from": FRIDAY_8}


async def ask(client, station="영등포구청", **params):
    return await client.get(URL.format(station), params={**LINE_5, **params})


async def test_timetable_endpoint(client, sample_timetable):
    r = await ask(client)
    body = r.json()
    assert r.status_code == 200 and len(body["trains"]) == 4
    assert (body["stationId"], body["line"], body["source"]) == ("영등포구청", "5호선", "official")
    assert set(body["trains"][0]) == {"departsAt", "destination", "isExpress", "trainNo", "source"}
    assert body["trains"][0]["departsAt"] >= "2026-11-13T08:00:00"
    assert body["trains"][0]["destination"] == "방화"


async def test_timetable_count(client, sample_timetable):
    assert len((await ask(client, count=2)).json()["trains"]) == 2


async def test_timetable_normalizes_line(client, sample_timetable):
    body = (await ask(client, line="05호선")).json()
    assert body["line"] == "5호선" and body["trains"]


async def test_timetable_holiday_uses_holiday_runs(client, services):
    add_departures(services, "영등포구청", "5호선", "하행", [("08:10:00", "마천", "1")], days=(1,))
    add_departures(services, "영등포구청", "5호선", "하행", [("08:20:00", "마천", "3")], days=(3,))
    christmas = "2026-12-25T08:00:00+09:00"
    body = (await ask(client, direction="하행", count=1, **{"from": christmas})).json()
    assert [t["trainNo"] for t in body["trains"]] == ["3"]


async def test_timetable_non_seoul_line_is_empty(client, sample_timetable):
    body = (await ask(client, "계양", line="인천1호선")).json()
    assert body["trains"] == [] and body["source"] == "none"


async def test_timetable_bad_params(client):
    for bad in ({"direction": "위로"}, {"from": "어제"}, {"count": 11}, {"count": 0}):
        assert (await ask(client, **bad)).status_code == 400, bad
    assert (await ask(client, "없는역")).status_code == 404


async def test_late_night_fills_from_next_day(client, sample_timetable):
    # 금요일 23:58: 그날 시간표에는 24:07·24:20·24:34 세 대뿐이다. 넷째는 토요일 첫차다.
    trains = (await ask(client, **{"from": "2026-11-13T23:58:00+09:00"})).json()["trains"]
    assert [t["departsAt"][:16] for t in trains] == [
        "2026-11-14T00:07",
        "2026-11-14T00:20",
        "2026-11-14T00:34",
        "2026-11-14T05:35",
    ]


SINBUNDANG = {"line": "신분당선", "from": "2026-11-18T07:00:00+09:00"}


async def test_measured_line_is_marked(client, services, measured_loaded):
    add_departures(services, "강남", "신분당선", "상행", [("07:05:00", "신사", None)], source=1)
    body = (await ask(client, "강남", **SINBUNDANG)).json()
    assert body["source"] == "measured"
    assert body["trains"][0]["departsAt"][11:16] == "07:05"


async def test_measured_line_is_silent_when_collection_has_stopped(
    client, services, measured_loaded, clock
):
    # 마지막 자료(2026-11-17)에서 14일이 넘으면 실측 시각을 내지 않는다. 공식 시간표는 그대로다.
    add_departures(services, "강남", "신분당선", "상행", [("07:05:00", "신사", None)], source=1)
    add_departures(services, "영등포구청", "5호선", "상행", [("08:10:00", "방화", "1")])
    clock.advance(30 * 86_400)
    assert (await ask(client, "강남", **SINBUNDANG)).json()["trains"] == []
    assert (await ask(client)).json()["trains"]


async def test_no_trips_yet_is_an_empty_answer(client):
    body = (await ask(client)).json()
    assert body == {**body, "trains": [], "source": "none"}


async def test_seed_answers_until_the_first_download(client, services, clock):
    """막 켜진 서버는 저장소에 든 운행표(data/trips_seed.json.gz)로 답한다."""
    store = MeasuredStore(services.http, "", clock, "data/trips_seed.json.gz")
    services.timetable._measured = store
    body = (await ask(client, "광명", line="1호선", **{"from": "2026-12-24T06:00:00+09:00"})).json()
    assert body["trains"][0]["departsAt"].startswith("2026-12-24T06:30:00")
    assert body["trains"][0]["destination"] == "영등포"
