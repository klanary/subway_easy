"""서버 운행표 색인(경로 설계 2026-11-18 §5.2). VM `ml/trips.py`가 만든 `trips-server`를 읽는다.

- 패턴 = 같은 정차 순서를 가진 운행 묶음. 운행은 첫 출발 순이고 서로 앞지르지 않으므로,
  어느 정차에서든 출발 시각이 운행 순서대로 커진다(이분 탐색이 된다).
- 시각은 정차 위치마다 `array('i')` 둘(운행 순 도착, 운행 순 출발). 객체를 운행·정차마다 만들지
  않고(작업 1 최종 리뷰: 무료 서버 512MB), 이분 탐색도 이 배열에서 바로 한다.
- 시각은 운행일 0시부터 초(24시 넘으면 86400 이상).
- `last_board`(있는 패턴만): 이 위치 뒤의 정차에서는 내리기만 한다. 6호선 상행 열차는 응암에서
  번호를 바꿔 순환으로 들어가므로, 순환 안에서 타는 것은 바뀐 번호(하행)의 운행이 맡는다.
"""

import math
from array import array
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from heapq import heappop, heappush
from operator import sub

from app.core.clock import KST
from app.models.schemas import TimetableTrain
from app.services.normalize import bare_no
from app.services.timetable import service_days, week_tag

KIND, VERSION = "trips-server", 1
_SOURCES = ("official", "measured")
UNREACHED = 10**9  # 닿지 못하는 자리의 시각(어떤 운행보다 늦다)
# 역 id는 둘이지만 서로 갈아타는 한 환승역(역 id → 대표 역 id). 실시간 조회·역 화면·이웃 역은 id마다
# 따로 쓰므로 합치지 않고, 경로 찾기에서만 같은 자리로 본다.
_SAME_PLACE = {"이수": "총신대입구"}


def place_of(station_id: str) -> str:
    """경로 찾기에서 이 역이 속한 자리. 보통은 역 id 그대로다."""
    return _SAME_PLACE.get(station_id, station_id)


@dataclass(frozen=True, slots=True)
class TripMeta:
    train_no: str | None
    express: bool
    dest: str | None
    source: str  # "official" | "measured"
    estimated: bool


@dataclass(frozen=True, slots=True)
class PlannedRun:
    """번호로 찾은 운행 하나. 시각은 운행일 0시부터 센 초다."""

    line: str
    direction: str
    meta: TripMeta
    stops: list[str]  # 서는 역 id
    arrs: list[int]
    deps: list[int]


class Pattern:
    __slots__ = ("line", "direction", "stops", "last_board", "n_trips", "arrs", "deps", "_meta")

    def __init__(
        self,
        line: str,
        direction: str,
        stops: tuple[int, ...],
        rows: list[list],
        last_board: int | None = None,
    ):
        self.line = line
        self.direction = direction
        self.stops = stops
        self.last_board = len(stops) - 1 if last_board is None else last_board
        self.n_trips = len(rows)
        times_by_trip = array("i")
        self._meta: list[TripMeta] = []
        for train_no, express, dest, source, estimated, times in rows:
            if len(times) != 2 * len(stops):
                raise ValueError("운행 시각 수가 정차 수와 맞지 않습니다")
            times_by_trip.extend(times)
            self._meta.append(
                TripMeta(train_no, bool(express), dest, _SOURCES[source], bool(estimated))
            )
        width = 2 * len(stops)
        self.arrs = [times_by_trip[2 * pos :: width] for pos in range(len(stops))]
        self.deps = [times_by_trip[2 * pos + 1 :: width] for pos in range(len(stops))]

    def arr(self, trip: int, pos: int) -> int:
        return self.arrs[pos][trip]

    def dep(self, trip: int, pos: int) -> int:
        return self.deps[pos][trip]

    def trip_meta(self, trip: int) -> TripMeta:
        return self._meta[trip]

    def earliest_trip(self, pos: int, after: int) -> int | None:
        """`pos` 정차를 `after` 이후(같은 초 포함)에 떠나는 첫 운행. 없으면 None."""
        found = bisect_left(self.deps[pos], after)
        return found if found < self.n_trips else None

    def latest_trip(self, pos: int, by: int) -> int | None:
        """`pos` 정차에 `by`까지(같은 초 포함) 닿는 마지막 운행. 없으면 None."""
        found = bisect_right(self.arrs[pos], by) - 1
        return found if found >= 0 else None


class DayTrips:
    def __init__(self, stations: list[str], patterns: list[Pattern]):
        self._stations = stations
        self._index = {station: i for i, station in enumerate(stations)}
        # 정차 번호 → 자리 번호(같은 자리인 역끼리 같다)
        self.places = [self._index.get(place_of(s), i) for i, s in enumerate(stations)]
        self.patterns = patterns
        # 패턴마다 서는 자리 번호
        self.place_stops = [tuple(self.places[s] for s in p.stops) for p in patterns]
        # 자리마다 거기서 탈 수 있는 (패턴, 위치)
        by_place: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for p, pattern in enumerate(patterns):
            for pos, place in enumerate(self.place_stops[p][: pattern.last_board + 1]):
                by_place[place].append((p, pos))
        self._by_place = dict(by_place)
        self._inbound = self._fastest_hops()
        self._by_no: dict[tuple[str, str, str], tuple[Pattern, int]] | None = None

    def _fastest_hops(self) -> dict[int, list[tuple[int, int]]]:
        """자리 → 바로 앞 자리들과, 거기서 떠나 여기 닿기까지 가장 짧은 시간(초)."""
        fastest: dict[tuple[int, int], int] = {}
        for pattern, places in zip(self.patterns, self.place_stops, strict=True):
            for pos in range(1, len(places)):
                hop = (places[pos], places[pos - 1])
                took = min(map(sub, pattern.arrs[pos], pattern.deps[pos - 1]), default=UNREACHED)
                # 잘못된 운행표의 음수를 그대로 두면 `least_seconds_to`가 끝나지 않는다
                fastest[hop] = max(0, min(took, fastest.get(hop, UNREACHED)))
        inbound: dict[int, list[tuple[int, int]]] = defaultdict(list)
        for (to, before), took in fastest.items():
            inbound[to].append((before, took))
        return dict(inbound)

    def least_seconds_to(self, dest: int) -> list[int]:
        """자리마다 `dest`까지 아무리 빨라도 걸리는 시간. 열차를 기다리지 않는다고 본다."""
        least = [UNREACHED] * len(self.places)
        least[dest] = 0
        heap = [(0, dest)]
        while heap:
            so_far, place = heappop(heap)
            if so_far > least[place]:
                continue
            for before, took in self._inbound.get(place, ()):
                if so_far + took < least[before]:
                    least[before] = so_far + took
                    heappush(heap, (so_far + took, before))
        return least

    def run_by_no(self, line: str, direction: str, train_no: str | None) -> PlannedRun | None:
        """그 번호의 운행. 한 호선·방향 안에서 번호는 겹치지 않는다(2026-12-22 운행표)."""
        if self._by_no is None:
            self._by_no = {
                (p.line, p.direction, bare_no(p.trip_meta(trip).train_no)): (p, trip)
                for p in self.patterns
                for trip in range(p.n_trips)
            }
        number = bare_no(train_no)
        found = self._by_no.get((line, direction, number)) if number else None
        if found is None:
            return None
        pattern, trip = found
        return PlannedRun(
            line=line,
            direction=direction,
            meta=pattern.trip_meta(trip),
            stops=[self._stations[s] for s in pattern.stops],
            arrs=[at[trip] for at in pattern.arrs],
            deps=[at[trip] for at in pattern.deps],
        )

    def patterns_at(self, stop: int) -> list[tuple[int, int]]:
        """그 정차와 같은 자리에서 탈 수 있는 (패턴 번호, 패턴 안 정차 위치)."""
        return self._by_place.get(self.places[stop], [])

    def departures(
        self,
        station_id: str,
        line: str,
        direction: str,
        after: int,
        count: int,
        ends_here: Callable[[str], bool],
    ) -> list[tuple[int, TripMeta]]:
        """그 역을 `after`초 이후 떠나는 운행 `count`개(출발 초, 운행)."""
        stop = self._index.get(station_id)
        if stop is None:
            return []
        found: list[tuple[int, TripMeta]] = []
        for p, pos in self.patterns_at(stop):
            pattern = self.patterns[p]
            if (pattern.line, pattern.direction) != (line, direction) or pattern.stops[pos] != stop:
                continue
            first = pattern.earliest_trip(pos, after)
            kept = 0
            for trip in range(pattern.n_trips if first is None else first, pattern.n_trips):
                meta = pattern.trip_meta(trip)
                if pos == len(pattern.stops) - 1:
                    # 마지막 정차. 행선지가 더 멀면 운행표가 모르는 역으로 떠난다
                    # (서해선 대곡의 일산행). 공식 시간표의 운행은 끝까지 다 안다.
                    if meta.source == "official" or meta.dest is None or ends_here(meta.dest):
                        continue
                elif pos == pattern.last_board:
                    meta = self._continues_as(pattern, trip)
                found.append((pattern.dep(trip, pos), meta))
                kept += 1
                if kept == count:
                    break
        found.sort(key=lambda x: x[0])
        return found[:count]

    def _continues_as(self, pattern: Pattern, trip: int) -> TripMeta:
        """`last_board`에서 번호를 바꿔 이어 가는 운행. 못 찾으면 이 운행 그대로."""
        leaves = pattern.dep(trip, pattern.last_board + 1)
        for other in self._next_patterns(pattern):
            found = other.earliest_trip(0, leaves)
            if found is not None and other.dep(found, 0) == leaves:
                return other.trip_meta(found)
        return pattern.trip_meta(trip)

    def _next_patterns(self, pattern: Pattern) -> list[Pattern]:
        """`last_board` 다음 정차에서 시작하는 같은 호선의 패턴들(번호를 바꾼 뒤의 길)."""
        at = self.patterns_at(pattern.stops[pattern.last_board + 1])
        return [
            self.patterns[p]
            for p, first in at
            if first == 0 and self.patterns[p].line == pattern.line
        ]

    def stops_ahead(self, pattern: Pattern, pos: int, end: int) -> tuple[int, ...]:
        """`pos`에서 탄 열차가 앞으로 서는 정차들. 번호를 바꾸는 열차는 `end`로 가는 뒤의 길이다."""
        rest = pattern.stops[pos + 1 :]
        if end in rest or not rest or pos != pattern.last_board:
            return rest
        return next((o.stops for o in self._next_patterns(pattern) if end in o.stops), rest)

    def stop_index(self, station_id: str) -> int | None:
        return self._index.get(station_id)

    def station_id(self, stop: int) -> str:
        return self._stations[stop]


class TripsData:
    def __init__(self, built_on: date, days: dict[int, DayTrips], stations: list[str]):
        self.built_on = built_on
        self._days = days
        self._empty = DayTrips(stations, [])

    @classmethod
    def from_artifact(cls, data: dict) -> "TripsData":
        if data.get("kind") != KIND or data.get("version") != VERSION:
            raise ValueError("운행표 형식이 다릅니다")
        stations = list(data["stations"])
        days = {
            int(day_type): DayTrips(
                stations,
                [
                    Pattern(
                        p["line"],
                        p["direction"],
                        tuple(p["stops"]),
                        p["trips"],
                        p.get("last_board"),
                    )
                    for p in patterns
                ],
            )
            for day_type, patterns in (data.get("day_types") or {}).items()
        }
        return cls(date.fromisoformat(data["built_on"]), days, stations)

    def day(self, day_type: int) -> DayTrips:
        return self._days.get(day_type, self._empty)

    def departures(
        self,
        station_id: str,
        line: str,
        direction: str,
        after: datetime,
        count: int,
        *,
        ends_here: Callable[[str], bool],
    ) -> list[TimetableTrain]:
        """`after` 이후 그 역을 떠나는 열차 `count`대. 모자라면 다음 운행일에서 채운다.

        `ends_here(행선지)`는 그 행선지가 이 역인지 알려 준다.
        """

        def on(day: date) -> list[TimetableTrain]:
            start = datetime.combine(day, time(0), tzinfo=KST)
            secs = math.ceil((after - start).total_seconds())
            rows = self.day(week_tag(day)).departures(
                station_id, line, direction, secs, count, ends_here
            )
            return [
                TimetableTrain(
                    departs_at=start + timedelta(seconds=dep),
                    destination=meta.dest,
                    is_express=meta.express,
                    train_no=meta.train_no,
                    source=meta.source,
                )
                for dep, meta in rows
            ]

        days = [day for day, _ in service_days(after)]
        found = [t for day in days for t in on(day)]
        if len(found) < count and any(self._runs_on(d, station_id, line, direction) for d in days):
            # 막차가 지난 밤에는 다음 날 첫차가 다음 열차다. 오늘 운행을 하나도 모르면(주말 실측이
            # 아직 없을 때) 다음 날 첫차를 다음 열차라고 하지 않는다(2026-11-22).
            found += on(days[-1] + timedelta(days=1))
        found.sort(key=lambda t: t.departs_at)
        return found[:count]

    def _runs_on(self, day: date, station_id: str, line: str, direction: str) -> bool:
        trips = self.day(week_tag(day))
        return bool(trips.departures(station_id, line, direction, 0, 1, lambda _: False))
