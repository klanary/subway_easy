import logging
from datetime import datetime

import httpx
import pytest

from app.clients.endpoints import SEOUL_REALTIME_BASE
from app.core.clock import KST
from app.core.config import Settings
from app.main import create_app
from app.services.station_index import StationIndex
from app.services.timetable_fill import directions
from tests.helpers import FIXTURES_DIR, FakeClock, fixture_response, load_fixture
from tests.timetable_helpers import add_departures


@pytest.fixture(autouse=True)
def _no_real_discord_webhook(monkeypatch):
    """셸이나 VM에 웹훅이 있어도 테스트가 진짜 Discord로 알림을 보내지 않게 한다."""
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)


@pytest.fixture
def http_log_levels():
    """httpx·httpcore 로거 수준을 바꾸는 테스트가 끝나면 원래대로 돌린다."""
    loggers = [logging.getLogger(name) for name in ("httpx", "httpcore")]
    saved = [logger.level for logger in loggers]
    yield
    for logger, level in zip(loggers, saved, strict=True):
        logger.setLevel(level)


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        _env_file=None,
        seoul_realtime_api_key="TESTSEOULKEY",
        metrics_token="TESTMETRICSTOKEN",
        measured_base_url="",
        trips_seed_path="",  # 사본은 쓰는 테스트에서만 켠다
        position_now_lines=[],  # 열차 위치 계산은 쓰는 테스트에서만 켠다
        position_watch_lines=[],
        upstream_retry_delay_sec=0,
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(datetime(2026, 11, 3, 8, 0, 0, tzinfo=KST).timestamp())


@pytest.fixture
def app(test_settings, clock):
    return create_app(test_settings, clock=clock)


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest.fixture
def services(app):
    return app.state.services


@pytest.fixture
def metrics(services):
    return services.metrics


@pytest.fixture
def limited_app(test_settings, clock):
    """IP별 요청 제한이 분당 3회인 앱."""
    return create_app(test_settings.model_copy(update={"rate_limit_per_minute": 3}), clock=clock)


@pytest.fixture
async def limited_client(limited_app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=limited_app), base_url="http://test"
    ) as c:
        yield c


@pytest.fixture
def limited_services(limited_app):
    return limited_app.state.services


@pytest.fixture
def sample_db(tmp_path):
    """합성 역 데이터(master_sample.csv)로 만든 stations.sqlite 경로."""
    from scripts.build_stations import build, read_master_csv, write_sqlite

    rows, _ = read_master_csv(FIXTURES_DIR / "master_sample.csv")
    path = tmp_path / "stations.sqlite"
    separate = {("양평", "경의중앙선"): "양평(경의중앙선)"}
    write_sqlite(build(rows, separate=separate, api_names={}), path)
    return path


@pytest.fixture
def sample_index(sample_db):
    return StationIndex.load(sample_db)


@pytest.fixture
def real_index():
    return StationIndex.load("data/stations.sqlite")


@pytest.fixture
async def sample_client(test_settings, clock, sample_db):
    app = create_app(
        test_settings.model_copy(update={"stations_db_path": str(sample_db)}), clock=clock
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c


@pytest.fixture
def seoul(respx_mock):
    """seoul("샘플.json"): 서울시 실시간 요청에 그 샘플로 답하게 하고 route를 돌려준다."""

    def use(name: str):
        return respx_mock.get(url__startswith=SEOUL_REALTIME_BASE).mock(
            return_value=fixture_response(name)
        )

    return use


@pytest.fixture
def sample_timetable(services):
    """몇 역의 모든 방향에 영등포구청 5호선 평일 상행의 실제 출발(방화행)을 넣는다."""
    _, body = load_fixture("seoul_timetable_yeongdeungpo_weekday_up.json")
    rows = [
        (r["LEFTTIME"], r["SUBWAYENAME"], r["TRAIN_NO"])
        for r in body["SearchSTNTimeTableByIDService"]["row"]
        if r["LEFTTIME"] != "00:00:00"
    ]
    for station, lines in {
        "영등포구청": ("2호선", "5호선"), "시청": ("1호선", "2호선"), "까치산": ("2호선", "5호선"),
    }.items():  # fmt: skip
        for line in lines:
            for direction in directions(line):
                add_departures(services, station, line, direction, rows)


@pytest.fixture
def measured_loaded(services):
    """실측 결과물 픽스처(tests/fixtures/measured)를 서버에 넣어 둔다(받기 없이)."""
    import json

    from app.services.measured import MeasuredData

    def load(name: str) -> dict:
        return json.loads((FIXTURES_DIR / "measured" / name).read_text(encoding="utf-8"))

    from ml.publish import server_b1, server_b2

    data = MeasuredData.from_artifacts(
        server_b1(load("b1_small.json")), server_b2(load("b2_small.json"))
    )
    services.measured.replace(data)
    return data
