"""서울시 실시간 도착을 전 역에 한 번씩 물어 "방향(상행·하행·내선·외선) → 다음 역"을 모은다.

사용법 (server/에서):
    SEOUL_KEY=<실시간 인증키> python -m scripts.fetch_directions [--lines 호선,호선] [역 id ...]

- 경로의 첫 탑승은 "다음 역"만 안다. 시간표는 방향으로 묻기 때문에 둘을 잇는 표가 필요하다
  (재설계 스펙 5.3). 결과는 data/raw/realtime_directions.json이고 scripts.build_stations의
  네 번째 입력이다.
- 낮(열차 운행 중)에 실행해야 한다. 조회 이름마다 1회 부른다(서울역 GTX-A·신촌 경의중앙선은
  노선 전용 이름으로 한 번 더, 도착 서비스와 같은 `StationIndex.realtime_queries`).
- 역 id를 주면 그 역만 묻고, --lines를 주면 그 호선만 모은다(일부 노선만 다시 모을 때).
"""

import argparse
import json
import os
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from urllib.parse import quote

import httpx

from app.clients.endpoints import SEOUL_REALTIME_BASE
from app.services.normalize import SUBWAY_ID_TO_LINE, arrival_direction
from app.services.remaining_time import parse_train_line_nm
from app.services.station_index import NEXT_STATION_FIXES, Station, StationIndex

OUT_PATH = Path("data/raw/realtime_directions.json")
QUOTA_CODE = "ERROR-337"  # 2026-11-12 실제 응답: {"status": 500, "code": "ERROR-337", ...}
OPPOSITE = {"상행": "하행", "하행": "상행", "내선": "외선", "외선": "내선"}


def _station_rows(
    index: StationIndex, station: Station, rows_by_name: dict[str, list[dict]]
) -> Iterator[tuple[str, str, dict]]:
    """역의 실시간 행을 (호선, 방향, 행)으로 준다. 모든 조회 이름의 응답을 본다."""
    for name, _ in index.realtime_queries(station):
        for item in rows_by_name.get(name, []):
            line = SUBWAY_ID_TO_LINE.get(str(item.get("subwayId")))
            direction = arrival_direction(item)
            if line is None or line not in station.lines or not direction:
                continue
            statn = item.get("statnNm")
            if statn and statn != name:
                continue  # 조회한 역이 아닌 역의 행: 그 방면은 이 역의 다음 역이 아니다
            yield line, direction, item


def collect(
    index: StationIndex,
    rows_by_name: dict[str, list[dict]],
    lines: frozenset[str] | None = None,
    known: Iterable[dict] = (),
) -> list[dict]:
    """실시간 행에서 (역, 호선, 방향, 다음 역)을 뽑는다. 다음 역을 우리 역으로 잇지 못하면 뺀다.

    `rows_by_name`은 조회 이름별 응답이다. `lines`를 주면 그 호선의 행만 쓴다.

    방면이 그 역 자신으로 오는 열차는 두 가지다. 그 방향의 다음 역을 아직 모르면, 반대 방향으로
    이 역에 닿는 이웃 역을 다음 역으로 쓴다. 이웃은 이번 결과와 `known`(이전 실행 결과)에서
    찾고, 하나일 때만 쓴다.
    - 예전 종착역(인천공항1터미널·종합운동장)에서 연장된 쪽으로 가는 열차(2026-12-18 실제 응답):
      그 열차의 방향.
    - 이 역에서 끝나는 열차: 되돌아 나가는 방향. 끝 역에는 들어오는 열차만 오고 나가는 열차는
      오지 않는 곳이 있다(2호선 까치산, 2026-12-19 실제 응답).
    """
    found: set[tuple[str, str, str, str]] = set()
    itself: set[tuple[str, str, str]] = set()  # 방면이 그 역 자신이라 다음 역을 모르는 방향
    for station in index.all():
        for line, direction, item in _station_rows(index, station, rows_by_name):
            if lines is not None and line not in lines:
                continue
            fixed = NEXT_STATION_FIXES.get((station.id, line, direction))
            if fixed is not None:  # 방면이 실제 다음 역과 다르게 오는 곳(6호선 응암 순환)
                found.add((station.id, line, direction, fixed))
                continue
            destination, towards = parse_train_line_nm(item.get("trainLineNm"))
            nxt = index.resolve_towards(towards, line) if towards else None
            if nxt is None:
                continue
            if nxt.id != station.id:
                found.add((station.id, line, direction, nxt.id))
                continue
            end = index.resolve(destination, line) if destination else None
            if end is not None:
                ends_here = end.id == station.id
                itself.add((station.id, line, OPPOSITE[direction] if ends_here else direction))
    edges = found | {(r["stationId"], r["line"], r["direction"], r["nextId"]) for r in known}
    for sid, line, direction in sorted(itself):
        if any(s == sid and ln == line and d == direction for s, ln, d, _ in edges):
            continue
        back = {s for s, ln, d, n in edges if (ln, d, n) == (line, OPPOSITE.get(direction), sid)}
        if len(back) == 1:
            found.add((sid, line, direction, back.pop()))
    return [
        {"stationId": s, "line": ln, "direction": d, "nextId": n} for s, ln, d, n in sorted(found)
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="실시간 도착에서 방향별 다음 역을 모은다.")
    parser.add_argument("--lines", help="쉼표로 나눈 호선 이름. 주면 그 호선만 모은다.")
    parser.add_argument("stations", nargs="*", help="물을 역 id. 안 주면 실시간이 되는 모든 역.")
    args = parser.parse_args(argv)
    key = os.environ.get("SEOUL_KEY", "")
    if not key:
        print("SEOUL_KEY 환경 변수에 서울시 실시간 인증키를 넣으세요.")
        return 2
    index = StationIndex.load("data/stations.sqlite")
    if args.stations:
        unknown = [s for s in args.stations if index.get(s) is None]
        if unknown:
            print(f"모르는 역 id: {unknown}")
            return 2
        chosen = [index.get(s) for s in args.stations]
    else:
        chosen = [s for s in index.all() if any(index.realtime_supported(x) for x in s.lines)]
    names = sorted({name for s in chosen for name, _ in index.realtime_queries(s)})
    lines = frozenset(x.strip() for x in args.lines.split(",")) if args.lines else None
    rows: dict[str, list[dict]] = {}
    with httpx.Client(timeout=10.0) as client:
        for name in names:
            url = f"{SEOUL_REALTIME_BASE}/{key}/json/realtimeStationArrival/0/50/{quote(name)}"
            try:
                body = client.get(url).json()
            except (httpx.HTTPError, ValueError):
                continue
            if body.get("code") == QUOTA_CODE:
                print(f"일일 한도 초과로 {len(rows)}개 역에서 멈춤")
                break
            rows[name] = body.get("realtimeArrivalList") or []
            time.sleep(0.05)
    # 이전 실행 결과와 합친다(시각마다 다니는 열차가 달라 모일수록 빈 방향이 줄어든다).
    old = json.loads(OUT_PATH.read_text(encoding="utf-8")) if OUT_PATH.exists() else []
    merged = {tuple(x.values()): x for x in [*old, *collect(index, rows, lines, known=old)]}
    result = [merged[k] for k in sorted(merged)]
    OUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"역 {len(names)}개 조회, 방향 {len(result)}개 저장 {OUT_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
