import re
import sqlite3
from dataclasses import replace

import httpx
import respx

from app.services.station_index import StationIndex
from ml.b0 import (
    B0,
    TIMETABLE_LINES,
    TimetableCache,
    fetch_timetables,
    main,
    station_codes,
    timetable_codes,
)
from scripts.build_stations import StationCodeRow, write_station_codes
from tests.helpers import fixture_response, load_fixture
from tests.ml_helpers import MON, trip, write_db

TIMETABLE_URL = re.compile(r"http://openapi\.seoul\.go\.kr:8088/[^/]+/json/SearchSTNTimeTable.*")
CODES = {("5호선", "X"): "2524"}  # 영등포구청(5호선)


def _rows() -> list[dict]:
    _, body = load_fixture("seoul_timetable_yeongdeungpo_weekday_up")
    return body["SearchSTNTimeTableByIDService"]["row"]


def _b0(tmp_path) -> B0:
    cache = TimetableCache(tmp_path / "tt")
    cache.save("2524", 1, 1, _rows())
    return B0(cache, CODES)


def test_cache_round_trip_and_miss(tmp_path):
    cache = TimetableCache(tmp_path / "tt")
    assert cache.rows("2524", 1, 1) is None
    cache.save("2524", 1, 1, _rows())
    assert len(TimetableCache(tmp_path / "tt").rows("2524", 1, 1)) == 198
    assert cache.rows("2524", 1, 2) is None


def test_departure_of_the_same_train_number(tmp_path):
    b0 = _b0(tmp_path)
    # 5004: 도착 05:49:50, 출발 05:50:20. 방향 0(상행) = INOUT_TAG 1.
    assert b0.departure(1, "5호선", 0, "X", train_no="5004", near_secs=0) == 21020
    assert b0.arrival(1, "5호선", 0, "X", train_no="5004") == 20990


def test_departure_falls_back_to_the_nearest_time(tmp_path):
    b0 = _b0(tmp_path)
    assert b0.departure(1, "5호선", 0, "X", train_no="없는번호", near_secs=21000) == 21020
    assert b0.departure(1, "5호선", 0, "X", train_no="없는번호", near_secs=3 * 3600) is None
    assert b0.arrival(1, "5호선", 0, "X", train_no="없는번호") is None


def test_after_midnight_rows_use_hours_past_24(tmp_path):
    # 5214: 24:33:40 도착, 24:34:10 출발.
    assert _b0(tmp_path).departure(1, "5호선", 0, "X", train_no="5214", near_secs=0) == 88450


def test_line_9_reads_the_timetable_of_the_trains_it_saw(tmp_path):
    """9호선은 위치 API의 0이 개화행이고, 시간표 API에서는 2(하행)가 개화행이다."""
    cache = TimetableCache(tmp_path / "tt")
    cache.save("4115", 1, 2, [{"TRAIN_NO": "9001", "LEFTTIME": "05:40:00"}])
    b0 = B0(cache, {("9호선", "X"): "4115"})
    assert b0.departures(1, "9호선", 0, "X") == [("9001", 5 * 3600 + 40 * 60)]
    assert b0.departures(1, "9호선", 1, "X") == []


def test_unknown_station_day_or_direction_is_none(tmp_path):
    b0 = _b0(tmp_path)
    assert b0.departure(1, "5호선", 0, "모르는역", train_no="5004", near_secs=21000) is None
    assert b0.departure(2, "5호선", 0, "X", train_no="5004", near_secs=21000) is None
    assert b0.departure(1, "5호선", 1, "X", train_no="5004", near_secs=21000) is None


def test_station_codes_cover_only_timetable_lines(tmp_path):
    index = StationIndex.load("data/stations.sqlite")
    banghwa = index.resolve("방화", "5호선")
    seoul = index.resolve("서울역", "1호선")
    yongmun = index.resolve("용문", "경의중앙선")
    events = trip(MON, 8 * 3600, line="5호선", stations=("1005000510",), statuses=(1,))
    events = [o.__class__(**{**vars(o), "station_id": banghwa.id}) for o in events]
    more = trip(MON, 8 * 3600, line="1호선", stations=("1001000133",), statuses=(1,))
    events += [o.__class__(**{**vars(o), "station_id": seoul.id}) for o in more]
    other = trip(MON, 8 * 3600, line="경의중앙선", stations=("1063075335",), statuses=(1,))
    events += [o.__class__(**{**vars(o), "station_id": yongmun.id}) for o in other]
    db = write_db(tmp_path / "c.sqlite", events)
    codes = station_codes(db, index)
    assert codes == {
        ("5호선", "1005000510"): index.station_code(banghwa.id, "5호선"),
        ("1호선", "1001000133"): index.station_code(seoul.id, "1호선"),
    }
    assert "경의중앙선" not in TIMETABLE_LINES and len(TIMETABLE_LINES) == 9


def test_timetable_codes_have_every_station_of_lines_1_to_9(real_index):
    codes = timetable_codes(real_index)
    # 실시간이 없어 수집기가 보지 못하는 역들(2026-12-19까지 운행표에 없던 역)
    assert codes[("4호선", "진접")] == "0405"
    assert codes[("4호선", "오남")] == "0406"
    assert codes[("4호선", "별내별가람")] == "0408"
    assert codes[("1호선", "광명")] == "1750"
    con = sqlite3.connect("file:data/stations.sqlite?mode=ro", uri=True)
    table = con.execute("SELECT line_name, station_id, station_cd FROM station_codes").fetchall()
    con.close()
    lines = {f"{n}호선" for n in range(1, 10)}
    assert codes == {(line, station_id): code for line, station_id, code in table if line in lines}


@respx.mock
def test_fetch_saves_rows_and_skips_what_is_cached(tmp_path):
    route = respx.get(TIMETABLE_URL).mock(
        return_value=fixture_response("seoul_timetable_yeongdeungpo_weekday_up")
    )
    cache = TimetableCache(tmp_path / "tt")
    targets = [("2524", 1, 1), ("2524", 1, 2)]
    with httpx.Client() as http:
        assert fetch_timetables(http, "GENERALKEY", targets, cache, sleep=lambda s: None) == (2, 0)
        assert fetch_timetables(http, "GENERALKEY", targets, cache, sleep=lambda s: None) == (0, 0)
    assert route.call_count == 2
    assert route.calls[0].request.url.path.endswith("/1/1000/2524/1/1/")
    assert len(cache.rows("2524", 1, 2)) == 198


@respx.mock
def test_fetch_keeps_no_data_as_empty_and_counts_failures(tmp_path, caplog):
    cache = TimetableCache(tmp_path / "tt")
    replies = [
        fixture_response("seoul_timetable_nodata"),
        httpx.Response(500, text="x"),
        httpx.ConnectError("http://openapi.seoul.go.kr:8088/GENERALKEY/json"),
    ]
    respx.get(TIMETABLE_URL).mock(side_effect=replies)
    targets = [("1", 1, 1), ("2", 1, 1), ("3", 1, 1)]
    with httpx.Client() as http:
        assert fetch_timetables(http, "GENERALKEY", targets, cache, sleep=lambda s: None) == (1, 2)
    assert cache.rows("1", 1, 1) == []
    assert cache.rows("2", 1, 1) is None
    assert "GENERALKEY" not in caplog.text


@respx.mock
def test_main_fetches_stations_the_collector_never_saw(tmp_path, monkeypatch, sample_db):
    """실시간이 없어 수집 DB에 없는 역(진접선, 광명)도 역 코드 표에 있으면 시간표를 받는다."""
    rows = [
        StationCodeRow("홍대입구", "2호선", "0239", "239"),
        StationCodeRow("이수", "7호선", "2738", "736"),  # 수집 DB에 없다
        StationCodeRow("홍대입구", "경의중앙선", "1264", "K314"),  # 시간표 API가 없는 노선
    ]
    write_station_codes(rows, sample_db)
    seen = trip(MON, 8 * 3600, line="2호선", stations=("1002000239",), statuses=(1,))
    write_db(
        tmp_path / "ml_data/collector.sqlite", [replace(o, station_id="홍대입구") for o in seen]
    )
    monkeypatch.chdir(tmp_path)  # 기본 경로(ml_data/…)가 여기를 가리킨다
    monkeypatch.setenv("SEOUL_OPENAPI_KEY", "GENERALKEY")
    monkeypatch.setitem(fetch_timetables.__kwdefaults__, "sleep", lambda s: None)
    reply = fixture_response("seoul_timetable_yeongdeungpo_weekday_up")
    respx.get(TIMETABLE_URL).mock(return_value=reply)
    assert main(["--stations-db", str(sample_db)]) == 0
    saved = {p.stem for p in (tmp_path / "ml_data/timetable_cache").iterdir()}
    assert saved == {
        "0239_1_1", "0239_1_2", "0239_2_1", "0239_2_2", "0239_3_1", "0239_3_2",
        "2738_1_1", "2738_1_2", "2738_2_1", "2738_2_2", "2738_3_1", "2738_3_2",
    }  # fmt: skip


def test_main_needs_the_general_key(tmp_path, monkeypatch):
    monkeypatch.delenv("SEOUL_OPENAPI_KEY", raising=False)
    env = tmp_path / ".env"
    env.write_text("SEOUL_POSITION_API_KEY=POS\n", encoding="utf-8")
    assert main(["--cache", str(tmp_path / "tt"), "--env-file", str(env)]) == 2


HOOK = "https://discord.com/api/webhooks/1/tok"


@respx.mock
def test_main_failure_sends_discord_alert(tmp_path, monkeypatch):
    monkeypatch.delenv("SEOUL_OPENAPI_KEY", raising=False)
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    route = respx.post(HOOK).mock(return_value=httpx.Response(204))
    env = tmp_path / ".env"
    env.write_text(f"DISCORD_WEBHOOK_URL={HOOK}\n", encoding="utf-8")
    assert main(["--cache", str(tmp_path / "tt"), "--env-file", str(env)]) == 2
    assert route.call_count == 1
    assert "subway-ml-official" in route.calls[0].request.read().decode()
