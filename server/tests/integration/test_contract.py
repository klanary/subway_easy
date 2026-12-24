"""서버의 답이 앱이 시험에서 읽는 예시(CONTRACT)와 같은지 본다.

앱의 시험(ContractTest.kt)이 같은 파일로 요청 주소와 답의 해석을 확인한다. 답이 일부러 바뀌었으면
`UPDATE_CONTRACT=1 pytest tests/integration/test_contract.py`로 예시를 다시 쓰고 앱 시험도 돌린다.
"""

import json
import os
import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.models import schemas
from app.services.trips import TripsData
from tests.integration.test_routes import trips_artifact
from tests.position_helpers import answer_arrivals, arrival, install_position_data

CONTRACT = Path(__file__).parents[3] / "android/app/src/test/resources/contract"
AT_8 = "2026-11-03T08:00:00+09:00"

CASES = {
    "health": ("/health", {}),
    "search": ("/v1/stations/search", {"q": "마포구청", "limit": 20}),
    "nearest": ("/v1/stations/nearest", {"lat": 37.5665, "lng": 126.978}),
    "nearest_none": ("/v1/stations/nearest", {"lat": 37.1, "lng": 125.1}),
    "arrivals": ("/v1/stations/시청/arrivals", {}),
    "arrivals_chosen": ("/v1/stations/시청/arrivals", {
        "line": "1호선", "towards": "종각", "reachSec": 660,
        "trainNo": "K147", "departsAt": "2026-11-03T08:10:00+09:00",
        "liveNo": "0147", "expectedAt": "2026-11-03T08:11:00+09:00",
    }),
    "arrivals_at": ("/v1/stations/마포/arrivals", {
        "line": "5호선", "at": "2026-11-03T08:04:00+09:00",
    }),
    "arrivals_no_trains": ("/v1/stations/계양/arrivals", {"line": "인천1호선"}),
    "timetable": ("/v1/stations/마포/timetable", {
        "line": "5호선", "direction": "하행", "from": AT_8, "count": 2,
    }),
    "routes": ("/v1/routes", {"from": "마포", "to": "노량진"}),
    "routes_depart_at": ("/v1/routes", {"from": "마포", "to": "노량진", "departAt": AT_8}),
    "routes_via": ("/v1/routes", {"from": "마포", "to": "노량진", "via": "여의도"}),
    "error_same_station": ("/v1/routes", {"from": "마포", "to": "마포"}),
}  # fmt: skip


@pytest.fixture(autouse=True)
def server_data(services, respx_mock, monkeypatch):
    """1호선 남영~종각의 실시간과 5·9호선 마포~노량진의 운행표."""
    monkeypatch.setenv("RENDER_GIT_COMMIT", "abc123")
    install_position_data(services)
    ours, line_1 = trips_artifact(), services.measured.current_trips()
    names = [*ours["stations"], "남영", "서울", "시청", "종각"]
    (north,) = line_1.day(1).patterns
    ours["stations"] = names
    ours["day_types"]["1"].append({
        "line": north.line, "direction": north.direction,
        "stops": [names.index(n) for n in ("남영", "서울", "시청", "종각")],
        "trips": [["K145", 1, "광운대", 0, 0, [28_800 + 60 * m for m in (1, 1, 5, 5, 7, 7, 9, 9)]]],
    })  # fmt: skip
    services.measured.replace_trips(TripsData.from_artifact(ours))
    answer_arrivals(respx_mock, [
        arrival(barvl="125", msg="2분 5초 후"), arrival(barvl="665", msg="11분 5초 후", no="0147"),
    ])  # fmt: skip


@pytest.mark.parametrize("name", CASES)
async def test_answer_matches_the_sample_the_app_reads(client, name):
    path, query = CASES[name]
    r = await client.get(path, params=query)
    answer = {
        "path": path,
        "query": {k: str(v) for k, v in query.items()},
        "status": r.status_code,
        "body": r.json(),
    }
    file = CONTRACT / f"{name}.json"
    if os.environ.get("UPDATE_CONTRACT"):
        text = json.dumps(answer, ensure_ascii=False, indent=2) + "\n"
        file.write_text(text, encoding="utf-8", newline="\n")
    assert json.loads(file.read_text(encoding="utf-8")) == answer


@pytest.mark.parametrize("name", CASES)
def test_server_knows_every_value_the_app_sends(app, name):
    """FastAPI는 모르는 값을 말없이 버린다. 이름이 바뀌면 답이 그대로여도 여기서 걸린다."""
    path, query = CASES[name]
    operation = app.openapi()["paths"][re.sub(r"(stations/)[^/]+(/)", r"\1{station_id}\2", path)]
    known = {p["name"] for p in operation["get"].get("parameters", []) if p["in"] == "query"}
    assert set(query) <= known


def test_every_sample_has_a_case():
    assert {f.stem for f in CONTRACT.glob("*.json")} == set(CASES)


# 지금 서버가 채우지 않는 필드
NEVER_SENT = {"Route.fare", "Step.routeName", "Step.boardAfter", "Step.transferTrains"}
RESPONSES = {
    "search": schemas.StationSearchResponse, "nearest": schemas.NearestResponse,
    "arrivals": schemas.ArrivalsResponse, "timetable": schemas.TimetableResponse,
    "routes": schemas.RoutesResponse,
}  # fmt: skip


def test_samples_fill_every_field():
    """늘 비어 있는 필드는 앱이 제대로 읽는지 알 수 없다. 새 필드를 더하면 예시에도 넣게 한다."""
    known, filled = set(), set()

    def walk(value) -> None:
        if isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, BaseModel):
            for field, info in type(value).model_fields.items():
                key = f"{type(value).__name__}.{info.alias}"
                if not info.exclude:
                    known.add(key)
                    if getattr(value, field) not in (None, []):
                        filled.add(key)
                walk(getattr(value, field))

    for name in CASES:
        if model := RESPONSES.get(name.split("_")[0]):
            sample = json.loads((CONTRACT / f"{name}.json").read_text(encoding="utf-8"))
            walk(model.model_validate(sample["body"]))
    assert known - filled == NEVER_SENT
