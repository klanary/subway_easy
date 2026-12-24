"""전 역 실시간 도착과 전 노선 열차 위치를 한 번씩 받아 재생 시험의 녹화본으로 저장한다.

사용법 (server/에서, 열차가 다니는 시간에): python -m scripts.record_replay 이름
→ tests/fixtures/replay/이름.json.xz. 이어서 `python -m tests.replay --update`로 기준을 만든다.

요청은 600번쯤이다. 키는 Settings(.env)에서 읽고, 저장하는 것은 응답의 열차 줄뿐이다.
한 곳이라도 받지 못하면 저장하지 않는다(빈 역이 "열차 없음"으로 기준에 남지 않게).
"""

import argparse
import json
import lzma
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import httpx

from app.clients.endpoints import SEOUL_REALTIME_BASE
from app.clients.seoul_subway import CODE_NO_DATA, CODE_OK, response_code
from app.core.clock import KST
from app.core.config import Settings
from app.core.logging import quiet_http_loggers
from app.services.station_index import StationIndex
from ml.collector import LINES

OUT_DIR = Path("tests/fixtures/replay")
WORKERS = 4
ATTEMPTS = 3


def query_names(index: StationIndex) -> list[str]:
    """서버가 실시간 도착을 물을 때 쓰는 모든 조회 이름."""
    return sorted({name for s in index.all() for name, _ in index.realtime_queries(s)})


def fetch_rows(http: httpx.Client, key: str, path: str, field: str) -> list[dict]:
    """열차 줄. 값이 null인 칸은 뺀다. 오류에는 키가 든 주소를 싣지 않는다."""
    problem = ""
    for _ in range(ATTEMPTS):
        try:
            body = http.get(f"{SEOUL_REALTIME_BASE}/{key}/json/{path}").json()
        except (httpx.HTTPError, ValueError) as e:
            problem = type(e).__name__
            continue
        code = response_code(body)
        if code == CODE_NO_DATA:
            return []
        if code == CODE_OK:
            return [{k: v for k, v in row.items() if v is not None} for row in body[field]]
        problem = str(code)
    raise RuntimeError(f"{path} 받기 실패: {problem}")


def record(
    http: httpx.Client, key: str, names: list[str], now: Callable[[], datetime]
) -> dict[str, object]:
    def positions(line: str) -> list[dict]:
        path = f"realtimePosition/0/200/{quote(line)}"
        return fetch_rows(http, key, path, "realtimePositionList")

    def arrivals(name: str) -> list[dict]:
        path = f"realtimeStationArrival/0/50/{quote(name)}"
        return fetch_rows(http, key, path, "realtimeArrivalList")

    with ThreadPoolExecutor(WORKERS) as pool:
        by_line = dict(zip(LINES, pool.map(positions, LINES), strict=True))
        by_name = dict(zip(names, pool.map(arrivals, names), strict=True))
    at = now().astimezone(KST).isoformat(timespec="seconds")
    return {"at": at, "arrivals": by_name, "positions": by_line}


def save(recording: dict[str, object], path: Path) -> None:
    body = json.dumps(recording, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.write_bytes(lzma.compress(body, preset=9))


def main() -> int:
    parser = argparse.ArgumentParser(description="재생 시험의 녹화본을 만든다.")
    parser.add_argument("name", help="녹화본 이름(예: 2026-12-24-낮)")
    args = parser.parse_args()
    quiet_http_loggers()
    settings = Settings()
    if not settings.seoul_realtime_api_key:
        print("SEOUL_REALTIME_API_KEY가 비어 있어요", file=sys.stderr)
        return 2
    names = query_names(StationIndex.load(settings.stations_db_path))
    with httpx.Client(timeout=10.0) as http:
        recording = record(http, settings.seoul_realtime_api_key, names, lambda: datetime.now(KST))
    path = OUT_DIR / f"{args.name}.json.xz"
    save(recording, path)
    trains = sum(len(rows) for rows in recording["arrivals"].values())
    print(f"저장 {path}: 조회 이름 {len(names)}개, 도착 {trains}줄, {recording['at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
