"""재생 시험의 녹화 도구: 열차 줄만 남기고, 하나라도 못 받으면 멈춘다."""

from datetime import datetime
from urllib.parse import unquote

import httpx
import pytest

from app.core.clock import KST
from ml.collector import LINES
from scripts.record_replay import record

KEY = "비밀키"


def answer(**bodies):
    """마지막 이름(역·노선)마다 정한 본문, 없으면 자료 없음."""

    def reply(request: httpx.Request) -> httpx.Response:
        name = unquote(request.url.raw_path.decode().rsplit("/", 1)[1])
        return httpx.Response(200, json=bodies.get(name, {"status": 500, "code": "INFO-200"}))

    return httpx.Client(transport=httpx.MockTransport(reply))


def test_keeps_train_rows_and_empty_stations():
    row = {"btrainNo": "2277", "trainCo": None}
    ok = {"errorMessage": {"code": "INFO-000"}, "realtimeArrivalList": [row]}
    at = datetime(2026, 12, 24, 15, 31, 24, tzinfo=KST)
    got = record(answer(성수=ok), KEY, ["성수", "부평구청"], lambda: at)
    assert got["arrivals"] == {"성수": [{"btrainNo": "2277"}], "부평구청": []}
    assert got["positions"] == {line: [] for line in LINES}
    assert got["at"] == "2026-12-24T15:31:24+09:00"


def test_stops_on_an_error_without_telling_the_key():
    failing = answer(성수={"status": 500, "code": "ERROR-337"})
    with pytest.raises(RuntimeError, match="ERROR-337") as e:
        record(failing, KEY, ["성수"], lambda: datetime.now(KST))
    assert KEY not in str(e.value)
