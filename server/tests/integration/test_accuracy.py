"""GET /v1/accuracy: VM이 채점한 결과를 노선별 비율로 보여 준다."""

import gzip
import hashlib
import json

import httpx
import pytest
import respx

from app.services.accuracy import summarize
from app.services.measured_store import MANIFEST_FILE, MeasuredStore

BASE = "https://example.test/measured"


def counts(n, within60, within180, late300, unknown=0):
    return {"n": n, "unknown": unknown, "within60": within60, "within180": within180,
            "late300": late300}  # fmt: skip


SCORED = {
    "kind": "accuracy", "version": 1,
    "days": [
        {"date": "2026-11-02", "built_on": "2026-11-02",
         "lines": {"1호선": counts(100, 30, 50, 20, 5), "9호선": counts(100, 90, 95, 1)}},
        {"date": "2026-11-03", "built_on": "2026-11-03",
         "lines": {"1호선": counts(300, 210, 250, 0)}},
    ],
}  # fmt: skip


async def test_no_result_yet(client):
    r = await client.get("/v1/accuracy")
    assert r.status_code == 200
    assert r.json() == {"days": 0, "dateFrom": None, "dateTo": None, "total": None, "lines": []}


@respx.mock
async def test_days_are_added_up_by_line(app, client):
    body = gzip.compress(json.dumps(SCORED, ensure_ascii=False).encode())
    entry = {"name": "accuracy-1.json.gz", "sha256": hashlib.sha256(body).hexdigest()}
    none = {"name": "x", "sha256": "0"}
    respx.get(f"{BASE}/{MANIFEST_FILE}").mock(
        return_value=httpx.Response(
            200, json={"built_at": "t", "b1": none, "b2": none, "accuracy": entry}
        )
    )
    respx.get(f"{BASE}/x").mock(return_value=httpx.Response(404))
    respx.get(f"{BASE}/accuracy-1.json.gz").mock(return_value=httpx.Response(200, content=body))
    async with httpx.AsyncClient() as http:
        store = MeasuredStore(http, BASE, app.state.services.clock)
        assert await store.refresh() is False  # 실측 파일은 없지만 정확도는 받는다
    app.state.services.measured = store

    got = (await client.get("/v1/accuracy")).json()
    assert (got["days"], got["dateFrom"], got["dateTo"]) == (2, "2026-11-02", "2026-11-03")
    line1 = {"line": "1호선", "asked": 400, "unknown": 5, "within1m": 0.6, "within3m": 0.75,
             "late5m": 0.05}  # fmt: skip
    assert got["lines"][0] == line1
    assert got["total"]["asked"] == 500 and got["total"]["line"] is None


def test_other_formats_are_refused():
    with pytest.raises(ValueError):
        summarize({"kind": "accuracy", "version": 99, "days": []})
