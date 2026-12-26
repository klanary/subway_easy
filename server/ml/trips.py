"""서버용 열차 운행표 만들기(설계 2026-11-18 §5.1).

- 공식(1~9호선): 시간표 캐시 행을 (요일, 호선, 방향, TRAIN_NO)로 묶어 운행 하나로.
  급행은 서는 역만 남긴다. 9호선은 서는 역에만 행이 있고, 1호선은 지나가는 역에도 있다.
  같은 번호가 3시간 넘게 끊기면 운행을 나눈다.
  6호선 상행은 응암에서 번호를 바꿔 들어가는 순환까지 이어 붙인다(`_ride_into_loop`).
- 실측(그 밖 노선): B1 칸을 열차 번호로 묶는다(도착 = 출발 − 그 역 평소 정차. 다만 앞 역에서
  가장 빨리 달려도 걸리는 시간보다 이르지 않게 한다, `min_ride_sec`). 번호로 못 묶는 노선
  (`slots`)은 첫 역 출발마다 B2 구간 중앙값을 이어 어림 운행을 만든다.
- 결과는 같은 정차 순서를 가진 운행끼리 묶은 패턴 목록이다. 한 패턴 안의 운행은 첫 출발 순이고
  서로 앞지르지 않는다(RAPTOR가 기대하는 성질).

시각은 운행일 0시부터 초(24시를 넘으면 86400 이상).
"""

import json
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise, takewhile
from pathlib import Path

from app.services.geo import haversine_m
from app.services.measured import direction_code, direction_name, directions
from app.services.timetable import OFFICIAL_LINES, is_express_row, is_passed_row, is_stray_row
from ml.corrections import AVG_SPEED_MPS, DEFAULT_DWELL_SEC

KIND, VERSION = "trips-server", 1
TRIP_GAP_SEC = 1_800  # 정차 사이가 이만큼 비면 같은 번호라도 다른 운행(역 사이는 길어야 몇 분)
MIN_HOP_SEC = 60
# 가장 빠른 주행: 이만큼으로 올렸다가 같은 만큼으로 줄인다. 공식 시간표(1~9호선, 2026-12-23)에서
# 이보다 빠른 구간은 1호선 1.4%뿐이고 나머지 호선에는 거의 없다. 1.0으로 하면 2호선도 4% 걸린다.
MAX_ACCEL_MPS2 = 1.2
TOP_SPEED_MPS = 33.0  # 시속 120km
TOP_SPEED_BY_LINE = {"GTX-A": 50.0}  # 시속 180km
MIN_DWELL_SEC = 15  # 도착을 늦출 때 남겨 두는 정차
# 6호선 응암 순환(응암 → 역촌 → … → 구산 → 응암, 한 방향). 새절에서 온 상행 열차는 응암에서 번호를
# 하행으로 바꿔 순환으로 들어가고 손님은 그대로 타고 간다. 공식 시간표는 그 출발을 응암 상행
# 파일에 하행 번호로 둔다(2026-12-18 확인. 한 번호가 두 방향 파일에 다 나오는 곳은 여기뿐이다).
LOOP_LINE, LOOP_STATION = "6호선", "응암"
LOOP_WAIT_SEC = 300  # 상행 도착 → 순환 출발(실제 20~140초), 순환 출발 → 역촌 도착(100초)


@dataclass
class _Stop:
    station: str
    arr: int
    dep: int


@dataclass
class _Trip:
    line: str
    direction: str
    day_type: int
    train_no: str | None
    express: int
    dest: str | None
    source: int  # 0 공식, 1 실측
    estimated: int
    stops: list[_Stop]
    last_statn: str | None = None  # 실측 운행의 마지막 관측 역(statn_id). 종착역까지 잇는 데 쓴다
    last_board: int | None = None  # 이 위치 뒤의 정차에서는 내리기만 한다(6호선 응암 순환)


def min_ride_sec(line: str, meters: float) -> int:
    """`meters` 떨어진 두 역을 서서 출발해 서기까지 가장 빨리 달리는 시간."""
    top = TOP_SPEED_BY_LINE.get(line, TOP_SPEED_MPS)
    if meters < top * top / MAX_ACCEL_MPS2:
        return round(2 * math.sqrt(meters / MAX_ACCEL_MPS2))
    return round(meters / top + top / MAX_ACCEL_MPS2)


def _secs(text: str | None) -> int | None:
    if not text or text == "00:00:00":
        return None
    try:
        h, m, s = (int(x) for x in text.split(":"))
    except ValueError:
        return None
    return h * 3600 + m * 60 + s


def _code_map(stations_db: Path) -> dict[str, tuple[str, str]]:
    con = sqlite3.connect(f"file:{Path(stations_db).as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT station_cd, station_id, line_name FROM station_codes").fetchall()
    finally:
        con.close()
    return {code: (station_id, line) for code, station_id, line in rows}


def station_coords(stations_db: Path) -> dict[str, tuple[float, float]]:
    con = sqlite3.connect(f"file:{Path(stations_db).as_posix()}?mode=ro", uri=True)
    try:
        return {
            sid: (lat, lng) for sid, lat, lng in con.execute("SELECT id, lat, lng FROM stations")
        }
    finally:
        con.close()


def _official(cache_dir: Path, stations_db: Path) -> list[_Trip]:
    codes = _code_map(stations_db)
    groups: dict[tuple, list[tuple[int, int, str, int, str | None]]] = defaultdict(list)
    for path in sorted(Path(cache_dir).glob("*.json")):
        try:
            code, week, inout = path.stem.split("_")
        except ValueError:
            continue
        mapped = codes.get(code)
        if mapped is None:
            continue
        station_id, line = mapped
        if line not in OFFICIAL_LINES:
            continue
        direction = directions(line)[int(inout) - 1]
        for r in json.loads(path.read_text(encoding="utf-8")):
            arr, dep = _secs(r.get("ARRIVETIME")), _secs(r.get("LEFTTIME"))
            if arr is None and dep is None:
                continue
            if is_stray_row(code, r) or is_passed_row(line, code, r):
                continue
            if arr is not None and dep is not None and arr - dep > TRIP_GAP_SEC:
                arr = None  # 07:32:30에 떠나는데 도착이 "24:00:00"인 줄(4호선 K4310 안산)
            arr = dep if arr is None else arr
            dep = arr if dep is None else dep
            express = int(is_express_row(line, r))
            key = (int(week), line, direction, str(r.get("TRAIN_NO") or ""))
            groups[key].append((arr, dep, station_id, express, r.get("SUBWAYENAME") or None))
    trips: list[_Trip] = []
    for (day_type, line, direction, train_no), stops in groups.items():
        stops.sort()
        run: list[tuple] = []
        for stop in stops:
            if run and stop[0] - run[-1][1] > TRIP_GAP_SEC:
                trips.append(_official_trip(day_type, line, direction, train_no, run))
                run = []
            run.append(stop)
        if run:
            trips.append(_official_trip(day_type, line, direction, train_no, run))
    _ride_into_loop(trips)
    return [t for t in trips if len(t.stops) >= 2]


def _ride_into_loop(trips: list[_Trip]) -> None:
    """응암에 온 상행 운행 뒤에 같은 열차가 도는 순환 구간을 잇는다.

    하행 운행은 역촌에서 시작하는 그대로 둔다. 하행 앞에 응암을 붙이면 한 운행이 응암에 두 번 서서
    응암 → 새절이 순환을 한 바퀴 돌 수 있다. 순환 안에서 타는 것은 실시간에 보이는 번호인 하행
    운행이 맡으므로, 이어 붙인 역에서는 내리기만 한다.
    """
    arrivals: dict[int, list[_Trip]] = defaultdict(list)
    departures: list[_Trip] = []  # 하행 번호로 응암 상행 파일에 든 정차 하나짜리
    downs: dict[tuple[int, str | None], list[_Trip]] = defaultdict(list)
    for t in trips:
        if t.line != LOOP_LINE:
            continue
        if t.direction == "하행":
            downs[t.day_type, t.train_no].append(t)
        elif t.stops[-1].station == LOOP_STATION:
            (arrivals[t.day_type] if len(t.stops) > 1 else departures).append(t)
    for departure in departures:
        leaves = departure.stops[0].dep
        same_no = downs[departure.day_type, departure.train_no]
        loop = next((t for t in same_no if 0 <= t.stops[0].arr - leaves <= LOOP_WAIT_SEC), None)
        if loop is None:
            continue
        waiting = [
            t
            for t in arrivals[departure.day_type]
            if t.last_board is None and 0 <= leaves - t.stops[-1].arr <= LOOP_WAIT_SEC
        ]
        # 방금 들어온 열차가 나간다. 앞선 도착이 없으면(첫차) 응암에서 시작하는 운행으로 둔다.
        trip = max(waiting, key=lambda t: t.stops[-1].arr, default=departure)
        trip.stops[-1].dep = leaves
        trip.last_board = len(trip.stops) - 1
        in_loop = takewhile(lambda s: s.station != LOOP_STATION, loop.stops)
        trip.stops.extend(replace(s) for s in in_loop)


def _official_trip(day_type, line, direction, train_no, run) -> _Trip:
    return _Trip(
        line=line,
        direction=direction,
        day_type=day_type,
        train_no=train_no or None,
        express=max(s[3] for s in run),
        dest=run[-1][4] or run[0][4],
        source=0,
        estimated=0,
        stops=[_Stop(s[2], s[0], s[1]) for s in run],
    )


def _measured(
    b1: dict, b2: dict | None, coords: dict[str, tuple[float, float]] | None = None
) -> list[_Trip]:
    coords = coords or {}
    stations = b1.get("stations") or {}
    modes = b1.get("modes") or {}
    dwell = {k: v["median"] for k, v in ((b2 or {}).get("dwell") or {}).items()}
    hops = (b2 or {}).get("hops") or {}

    def our_id(line: str, statn: str) -> str | None:
        return (stations.get(f"{line}|{statn}") or {}).get("station_id")

    def dwell_of(line: str, statn: str) -> int:
        return int(round(dwell.get(f"{line}|{statn}", DEFAULT_DWELL_SEC)))

    def arrival(line: str, previous: _Stop, station: str, arr: int, dep: int | None = None) -> int:
        """어림한 도착(`arr`)을 앞 역 출발 + 가장 빠른 주행보다 이르지 않게 늦춘다.

        위치 API가 도착을 일찍 알리는 노선(신분당선)은 정차가 길게 재여, "출발 - 정차"가 앞 역
        출발보다도 이를 수 있다. 관측된 출발(`dep`)이 있으면 짧게라도 서 있게 한다.
        """
        a, b = coords.get(previous.station), coords.get(station)
        ride = min_ride_sec(line, haversine_m(a[0], a[1], b[0], b[1])) if a and b else 0
        earliest = previous.dep + ride
        if dep is not None:
            earliest = min(earliest, dep - MIN_DWELL_SEC)
        return max(arr, earliest, previous.dep)

    def slow_ride_sec(line: str, from_statn: str, to_statn: str) -> float:
        """서지 않고 멀리 가는 급행(직통 서울 → 인천공항1터미널)을 둘로 나누지 않게 더하는 시간."""
        a, b = coords.get(our_id(line, from_statn)), coords.get(our_id(line, to_statn))
        return haversine_m(a[0], a[1], b[0], b[1]) / AVG_SPEED_MPS if a and b else 0

    numbered: dict[tuple, list[tuple]] = defaultdict(list)
    slots: dict[tuple, list[tuple]] = defaultdict(list)
    for key, entries in (b1.get("cells") or {}).items():
        day_type, line, code, statn = key.split("|")
        if line in OFFICIAL_LINES or our_id(line, statn) is None:
            continue
        direction = direction_name(line, int(code))
        for e in entries:
            item = (int(e["secs"]), statn, e.get("dest_name"), 1 if e.get("express") else 0)
            if modes.get(line) in ("train_no", "passes") and e.get("train_no"):
                numbered[(int(day_type), line, direction, e["train_no"])].append(item)
            else:
                slots[(int(day_type), line, direction, int(code), statn)].append(item)

    # B2 구간: (호선, 방향 코드, 앞 역) → (다음 역, 중앙값). 같은 앞 역에 여럿이면 표본이 많은 것.
    next_of: dict[tuple[str, int, str], tuple[str, float]] = {}
    has_incoming: set[tuple[str, int, str]] = set()
    best_n: dict[tuple[str, int, str], int] = {}
    for key, stats in hops.items():
        line, code, a, b, express = key.split("|")
        if express != "0":
            continue
        k = (line, int(code), a)
        if stats.get("n", 0) >= best_n.get(k, -1):
            next_of[k] = (b, float(stats["median"]))
            best_n[k] = stats.get("n", 0)
        has_incoming.add((line, int(code), b))
    reverse = {
        (key.split("|")[0], int(key.split("|")[1]), key.split("|")[2], key.split("|")[3]): float(
            stats["median"]
        )
        for key, stats in hops.items()
        if key.endswith("|0")
    }
    statn_by_name = {
        (key.split("|")[0], value.get("name")): key.split("|")[1] for key, value in stations.items()
    }

    def is_behind(line: str, code: int, target: str, current: str) -> bool:
        """같은 방향으로 `target`에서 떠난 열차가 `current`에 닿는가(= 이미 지나온 역인가)."""
        at, seen = target, set()
        while at not in seen:
            seen.add(at)
            step = next_of.get((line, code, at))
            if step is None:
                return False
            at = step[0]
            if at == current:
                return True
        return False

    def to_terminal(trip: _Trip, last_statn: str) -> None:
        """B1에는 종착역 출발이 없다(그 역은 반대 방향에만 나온다). 행선지까지 B2 구간으로 잇는다.

        행선지까지 구간이 이어지지 않으면 그대로 둔다(최종 리뷰 #1).
        종점에 닿은 열차는 돌아 나갈 행선지를 미리 단다(우이신설선 신설동의 "북한산우이"행).
        그 역은 다음 역이 아니라 지나온 역이므로 잇지 않고, 마지막 역을 행선지로 적는다.
        한 역에서만 보인 열차는 바로 다음이 종착역일 때만 잇는다. 더 멀면 그 사이 역에서 보이지
        않은 까닭이 있다(돌아 나가는 열차의 옛 번호: 우이신설선 북한산우이의 신설동행).
        급행은 어느 역에 서는지 모르므로 종착역만 더하고, 시간은 급행이 달린 구간이 있으면 그것을
        쓴다(역을 건너뛴 구간도 있다). 모든 역에 서는 열차의 시간으로는 직통이 15분 늦게 닿는다.
        """
        target = statn_by_name.get((trip.line, trip.dest))
        if target is None or target == last_statn:
            return
        code = direction_code(trip.line, trip.direction)
        # B2 구간은 도착 → 도착이므로 늦추기 전의 도착(출발 - 정차)에서 잇는다.
        previous = trip.stops[-1]
        arr = previous.dep - dwell_of(trip.line, last_statn)
        current, added, seen = last_statn, [], {last_statn}
        reached = {last_statn: arr}  # 지나온 역 → 늦추기 전의 도착
        while current != target:
            step = next_of.get((trip.line, code, current))
            direct = hops.get(f"{trip.line}|{code}|{current}|{target}|1") if trip.express else None
            if step is None and direct is not None:
                step = (target, direct["median"])  # 급행만 다니는 구간(ITX 청량리 → 용산)
            if step is None:
                # 종착역으로 들어오는 구간은 관측이 거의 없다(종착 도착이 잘 안 찍힘).
                # 바로 다음이 종착역이면 반대 방향의 같은 구간 시간을 쓴다.
                back = reverse.get((trip.line, 1 - code, target, current))
                if back is None:
                    if is_behind(trip.line, code, target, current):
                        trip.dest = stations[f"{trip.line}|{last_statn}"].get("name")
                        return
                    # 양방향 모두 관측이 없으면(공항철도 종착역) 직선거리 ÷ 평균 속도로 어림한다.
                    if len(trip.stops) == 1:
                        return
                    a, b = (
                        coords.get(our_id(trip.line, current)),
                        coords.get(our_id(trip.line, target)),
                    )
                    if a is None or b is None:
                        return
                    back = max(MIN_HOP_SEC, haversine_m(a[0], a[1], b[0], b[1]) / AVG_SPEED_MPS)
                step = (target, back)
            current, took = step
            station = our_id(trip.line, current)
            if current in seen or station is None:
                return
            seen.add(current)
            arr += int(round(took))
            if trip.express:
                fast = (
                    since + int(round(hops[key]["median"]))
                    for before, since in reached.items()
                    if (key := f"{trip.line}|{code}|{before}|{current}|1") in hops
                )
                arr = min([arr, *fast])
            reached[current] = arr
            at = arrival(trip.line, previous, station, arr)
            previous = _Stop(station, at, at + dwell_of(trip.line, current))
            added.append(previous)
        if len(trip.stops) == 1 and len(added) > 1:
            return
        added[-1].dep = added[-1].arr  # 종착역은 떠나지 않는다
        if trip.express:
            added = added[-1:]
        trip.stops.extend(added)

    trips: list[_Trip] = []
    for (day_type, line, direction, name), items in numbered.items():
        # 여러 날을 묶은 노선(신분당선)의 묶음 이름은 실제 열차 번호가 아니므로 내보내지 않는다.
        train_no = None if modes.get(line) == "passes" else name
        items.sort()
        run: list[tuple] = []
        for item in items:
            if run and item[0] - run[-1][0] > TRIP_GAP_SEC + slow_ride_sec(
                line, run[-1][1], item[1]
            ):
                trips.append(
                    _measured_trip(day_type, line, direction, train_no, run, our_id, dwell_of)
                )
                run = []
            run.append(item)
        if run:
            trips.append(_measured_trip(day_type, line, direction, train_no, run, our_id, dwell_of))
    for trip in trips:
        for before, stop in pairwise(trip.stops):
            stop.arr = arrival(trip.line, before, stop.station, stop.arr, stop.dep)
        to_terminal(trip, trip.last_statn)

    # 번호로 못 묶는 노선: 들어오는 구간이 없는 역(첫 역)의 출발마다 구간을 이어 간다.
    for (day_type, line, direction, code, statn), items in slots.items():
        if (line, code, statn) in has_incoming:
            continue  # 첫 역의 출발만 운행의 시작으로 쓴다
        for secs, _, dest, express in items:
            if express:
                continue  # 급행은 서는 역을 모르므로 일반 구간으로 잇지 않는다
            end = statn_by_name.get((line, dest))
            stops: list[_Stop] = []
            arr = secs - dwell_of(line, statn)
            current, seen = statn, set()
            while current is not None and current not in seen and our_id(line, current):
                seen.add(current)
                step = next_of.get((line, code, current)) if current != end else None
                dep = arr + dwell_of(line, current) if step is not None else arr
                if not stops:
                    dep = secs
                stops.append(_Stop(our_id(line, current), arr, dep))
                if step is None:
                    break
                previous = current
                current, took = step
                back = reverse.get((line, 1 - code, current, previous)) if len(stops) == 1 else None
                if back is not None:
                    # 첫 역 도착→다음 역 도착에는 첫 역에서 오래 서 있던 시간이 섞인다.
                    # 반대 방향(다음 역 정차 포함)으로 달리는 시간을 구해 첫 역 출발에 더한다.
                    arr = secs + int(round(back)) - dwell_of(line, current)
                else:
                    arr = stops[-1].arr + int(round(took))
                arr = arrival(line, stops[-1], our_id(line, current) or "", arr)
            if len(stops) >= 2:
                trips.append(_Trip(line, direction, day_type, None, express, dest, 1, 1, stops))
    return [t for t in trips if len(t.stops) >= 2]


def _measured_trip(day_type, line, direction, train_no, run, our_id, dwell_of) -> _Trip:
    stops = [
        _Stop(our_id(line, statn), secs - dwell_of(line, statn), secs) for secs, statn, _, _ in run
    ]
    return _Trip(
        line=line,
        direction=direction,
        day_type=day_type,
        train_no=train_no,
        express=max(item[3] for item in run),
        dest=run[-1][2] or run[0][2],
        source=1,
        estimated=0,
        stops=stops,
        last_statn=run[-1][1],
    )


def _overtakes(earlier: _Trip, later: _Trip) -> bool:
    return any(
        b.arr < a.arr or b.dep < a.dep for a, b in zip(earlier.stops, later.stops, strict=True)
    )


def build_trips(
    cache_dir: Path | None,
    stations_db: Path,
    b1: dict | None,
    b2: dict | None,
    *,
    built_on: date,
) -> dict:
    """서버용 운행표(`trips-server`). 형식은 구현 계획 2026-11-18 Task 1.

    `last_board`는 응암 순환으로 들어가는 패턴에만 있다(뜻은 `app/services/trips.py`).
    """
    trips = _official(cache_dir, stations_db) if cache_dir is not None else []
    if b1 is not None:
        trips += _measured(b1, b2, station_coords(stations_db))

    station_index: dict[str, int] = {}

    def idx(station: str) -> int:
        if station not in station_index:
            station_index[station] = len(station_index)
        return station_index[station]

    grouped: dict[tuple, list[_Trip]] = defaultdict(list)
    for trip in trips:
        stations = tuple(s.station for s in trip.stops)
        grouped[trip.day_type, trip.line, trip.direction, stations, trip.last_board].append(trip)

    day_types: dict[str, list[dict]] = {"1": [], "2": [], "3": []}
    for (day_type, line, direction, stops, last_board), members in sorted(
        grouped.items(), key=lambda kv: kv[0][:3]
    ):
        members.sort(key=lambda t: t.stops[0].dep)
        lanes: list[list[_Trip]] = []  # 앞지르지 않는 운행끼리
        for trip in members:
            for lane in lanes:
                if not _overtakes(lane[-1], trip):
                    lane.append(trip)
                    break
            else:
                lanes.append([trip])
        for lane in lanes:
            day_types.setdefault(str(day_type), []).append(
                {
                    "line": line,
                    "direction": direction,
                    "stops": [idx(s) for s in stops],
                    **({} if last_board is None else {"last_board": last_board}),
                    "trips": [
                        [
                            t.train_no,
                            t.express,
                            t.dest,
                            t.source,
                            t.estimated,
                            [x for s in t.stops for x in (s.arr, s.dep)],
                        ]
                        for t in lane
                    ],
                }
            )
    return {
        "kind": KIND,
        "version": VERSION,
        "built_on": built_on.isoformat(),
        "stations": list(station_index),
        "day_types": day_types,
    }
