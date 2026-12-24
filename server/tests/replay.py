"""녹화한 전 역 응답을 실제 서버 조립에 넣고, 역마다 보일 열차를 한 줄씩 적는다.

기준(`fixtures/replay/이름.txt`)은 옳다고 확인한 답이 아니라 지금 서버의 답이다. 도착 규칙을 고친 뒤
어느 역이 바뀌었는지 모두 보려고 둔다. 뜻한 변화면 기준을 다시 만들고 git diff로 줄마다 확인한다.

    python -m tests.replay --update      (server/에서)

- 도착·위치: `scripts/record_replay.py`가 녹화한 서울시 응답.
- 운행표·실측 결과물: `artifacts.json.xz`(운행표 2026-12-22, B1·B2 2026-12-18). 녹화본이 함께 쓴다.
- 1~9호선 시간표 API: 녹화가 없어 운행표의 출발로 만든다.
  1호선에는 빈 응답을 주어 서버가 받아 둔 사본을 쓰게 한다.
  만든 응답에는 종착역에 닿는 줄이 없고, 6호선 응암 상행의 번호가 실제 응답과 다르다.
"""

import argparse
import asyncio
import json
import logging
import lzma
import re
from collections import defaultdict
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import httpx

from app.clients.seoul_timetable import SERVICE
from app.core.config import Settings
from app.main import create_app
from app.models.schemas import ArrivalsResponse, Train
from app.services.measured import MeasuredData
from app.services.station_index import StationIndex
from app.services.timetable import OFFICIAL_LINES
from app.services.timetable_service import inout_tag
from app.services.trips import TripsData
from tests.helpers import FIXTURES_DIR

REPLAY_DIR = FIXTURES_DIR / "replay"
ARTIFACTS = "artifacts"
AT_LATER = timedelta(minutes=30)
REACH_SEC = 600  # 통학 알림: 역까지 10분
_REALTIME = re.compile(r"/json/(realtimeStationArrival|realtimePosition)/\d+/\d+/([^/]+)$")
_TIMETABLE = re.compile(rf"/json/{SERVICE}/\d+/\d+/([^/]+)/(\d)/(\d)/$")
_NO_TRAINS = {"status": 500, "code": "INFO-200"}
_NO_TIMETABLE = {"RESULT": {"CODE": "INFO-200"}}


def recordings() -> list[str]:
    names = sorted(p.name.removesuffix(".json.xz") for p in REPLAY_DIR.glob("*.json.xz"))
    return [n for n in names if n != ARTIFACTS]


def baseline_path(name: str) -> Path:
    return REPLAY_DIR / f"{name}.txt"


def _load(name: str) -> dict:
    return json.loads(lzma.decompress((REPLAY_DIR / f"{name}.json.xz").read_bytes()))


def _hms(secs: int) -> str:
    return f"{secs // 3600:02d}:{secs // 60 % 60:02d}:{secs % 60:02d}"


def _timetable_rows(trips: dict) -> dict[tuple[str, str, int, int], list[dict]]:
    """(역 id, 호선, 요일 구분, 방향 번호) → 시간표 API 모양의 출발 줄."""
    out: dict[tuple[str, str, int, int], list[dict]] = defaultdict(list)
    for day_type, patterns in trips["day_types"].items():
        for p in patterns:
            if p["line"] not in OFFICIAL_LINES - {"1호선"}:
                continue
            last = p.get("last_board", len(p["stops"]) - 2)
            for train_no, express, dest, _, _, times in p["trips"]:
                for pos, stop in enumerate(p["stops"][: last + 1]):
                    key = (trips["stations"][stop], p["line"], int(day_type))
                    out[(*key, inout_tag(p["direction"]))].append(
                        {
                            "TRAIN_NO": train_no,
                            "ARRIVETIME": _hms(times[2 * pos]),
                            "LEFTTIME": _hms(times[2 * pos + 1]),
                            "SUBWAYENAME": dest,
                            "EXPRESS_YN": "D" if express else "G",
                        }
                    )
    return out


class _Seoul:
    """녹화본으로 답하는 서울시 API. 녹화에 없는 것을 물으면 시험을 멈춘다."""

    def __init__(self, recording: dict, trips: dict, index: StationIndex):
        self._recording = recording
        self._rows = _timetable_rows(trips)
        self._station_of = {
            index.station_code(s.id, line): (s.id, line) for s in index.all() for line in s.lines
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.raw_path.decode()
        if found := _REALTIME.search(path):
            kind, name = found[1], unquote(found[2])
            if kind == "realtimePosition":
                rows, field = self._recording["positions"][name], "realtimePositionList"
            else:
                rows, field = self._recording["arrivals"][name], "realtimeArrivalList"
            ok = {"errorMessage": {"status": 200, "code": "INFO-000"}, field: rows}
            body = ok if rows else _NO_TRAINS
        elif found := _TIMETABLE.search(path):
            station_line = self._station_of[found[1]]
            rows = self._rows.get((*station_line, int(found[2]), int(found[3])))
            ok = {SERVICE: {"RESULT": {"CODE": "INFO-000"}, "row": rows}}
            body = ok if rows else _NO_TIMETABLE
        else:
            raise AssertionError(f"녹화하지 않은 요청: {request.url.host}")
        return httpx.Response(200, json=body)


def _train(t: Train) -> str:
    left = "?" if t.remaining_sec is None else f"{t.remaining_sec}초"
    marks = "".join([" 급행" if t.is_express else "", " 막차" if t.is_last else ""])
    where = f" @{t.current_station}" if t.current_station else ""
    return f"{t.destination}행 {left} {t.train_no} {t.basis}{marks}{where}"


def _lines(label: str, answer: ArrivalsResponse) -> Iterator[str]:
    if not answer.groups:
        yield f"{label} | 없음"
    for g in answer.groups:
        way = f"{g.line} {g.direction} {g.prev_station}>{g.next_station} 방면:{g.towards}"
        yield f"{label} | {way} | {g.source} | " + " / ".join(map(_train, g.trains))


async def replay(name: str) -> list[str]:
    """녹화한 순간의 모든 역을 세 가지로 묻는다: 지금, 30분 뒤 시각, 방면마다 통학 알림."""
    recording, artifacts = _load(name), _load(ARTIFACTS)
    now = datetime.fromisoformat(recording["at"])
    # 노선별 위치 계산 설정은 배포 서버와 같은 기본값을 쓴다.
    settings = Settings(
        _env_file=None,
        seoul_realtime_api_key="TESTSEOULKEY",
        seoul_openapi_key="TESTOPENAPIKEY",
        measured_base_url="",
        upstream_retry_delay_sec=0,
    )
    seoul = _Seoul(recording, artifacts["trips"], StationIndex.load(settings.stations_db_path))
    app = create_app(settings, clock=now.timestamp, transport=httpx.MockTransport(seoul))
    services = app.state.services
    services.measured.replace(MeasuredData.from_artifacts(artifacts["b1"], artifacts["b2"]))
    services.measured.replace_trips(TripsData.from_artifact(artifacts["trips"]))
    out: list[str] = []
    # 요청 수 제한에 걸리지 않게 서비스를 바로 부른다.
    ask = services.arrivals.get_arrivals
    try:
        for station in sorted(services.stations.all(), key=lambda s: s.id):
            answer, _ = await ask(station.id)
            out += _lines(f"지금 | {station.id}", answer)
            later, _ = await ask(station.id, at=now + AT_LATER)
            out += _lines(f"30분 뒤 | {station.id}", later)
            for line, towards in dict.fromkeys(
                (g.line, g.next_station) for g in answer.groups if g.next_station
            ):
                commute, _ = await ask(station.id, line, towards, reach_sec=REACH_SEC)
                out += _lines(f"통학 | {station.id} → {towards}", commute)
    finally:
        await services.http.aclose()
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="재생 시험의 기준을 다시 만든다.")
    parser.add_argument("--update", action="store_true", required=True)
    parser.parse_args()
    logging.disable(logging.WARNING)
    for name in recordings():
        lines = asyncio.run(replay(name))
        baseline_path(name).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        print(f"{name}: {len(lines)}줄")


if __name__ == "__main__":
    main()
