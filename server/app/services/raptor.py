"""운행표 RAPTOR 경로 검색(경로 설계 2026-11-18 §5.2). 외부 호출 없는 순수 모듈.

- 정류장 = 우리 역 id(호선 무관). 같은 역에서 내린 시각 이후(같은 초 포함) 떠나는 열차로 갈아탄다
  (환승 걷는 시간 0, 사용자 결정 2026-11-17).
  4호선 총신대입구와 7호선 이수처럼 id가 둘인 환승역은 같은 자리로 본다(`DayTrips.places`).
- 라운드 k = 열차 k대를 탄 것. 최대 5라운드(환승 4번).
- 결과는 환승 횟수별 가장 이른 도착 중 파레토(환승을 늘려도 더 빨라지지 않으면 뺌), 최대 5개.
- 운행일: 05시 전이면 전날 운행일도 본다. 그날 못 닿으면 다음 운행일 첫차부터 한 번 더.
"""

from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from app.core.clock import KST
from app.services.timetable import service_days, week_tag
from app.services.trips import UNREACHED, DayTrips, TripsData, place_of

MAX_ROUNDS = 5
MAX_RESULTS = 5
# 2호선 본선(2xxx)은 성수에서 열차 번호만 바꾸고 같은 차량이 계속 달린다(`_same_train`).
RENUMBER_LINE, RENUMBER_STATION, RENUMBER_SERIES = "2호선", "성수", "2"
CONTINUE_SEC = 300  # 성수 도착 → 바뀐 번호로 출발(대개 60초)


@dataclass(frozen=True)
class Departure:
    """탈 역을 떠나 내릴 역에 서는 같은 노선·방향의 열차: 고른 열차와 그다음 열차.

    앱의 "다음 열차"와 루틴 미리 보기가 쓴다.
    """

    departs_at: datetime
    train_no: str | None
    dest: str | None
    express: bool
    # 후보 열차(열차 고르기 설계 2026-11-18)에서만 채운다: 내릴 역 도착, 출처, 어림 여부
    arrives_at: datetime | None = None
    source: str = "official"
    estimated: bool = False


@dataclass(frozen=True)
class Ride:
    line: str
    direction: str
    train_no: str | None
    express: bool
    dest: str | None
    source: str
    estimated: bool
    board_station: str
    alight_station: str
    departs_at: datetime
    arrives_at: datetime
    stops: list[str]
    departures: tuple[Departure, ...] = ()


def _stays_on(before: Ride, after: Ride) -> bool:
    """번호를 모르는 노선은 같은 열차인지 알 수 없어 갈아타는 것으로 본다."""
    return (
        before.train_no is not None
        and (before.line, before.direction, before.train_no)
        == (after.line, after.direction, after.train_no)
        and before.alight_station == after.board_station
    )


@dataclass(frozen=True)
class Journey:
    rides: list[Ride]

    @property
    def departs_at(self) -> datetime:
        return self.rides[0].departs_at

    @property
    def arrives_at(self) -> datetime:
        return self.rides[-1].arrives_at

    @property
    def transfers(self) -> int:
        """갈아타는 횟수. 경유역을 같은 열차로 지나면 구간은 나뉘어도 갈아타는 것이 아니다."""
        pairs = zip(self.rides, self.rides[1:], strict=False)
        return sum(not _stays_on(before, after) for before, after in pairs)


# 라운드 k에 어느 자리에 닿게 한 승차: (기록한 라운드, 패턴, 운행, 탄 위치, 내린 위치)
_Parent = tuple[int, int, int, int, int]


def _raptor(
    day: DayTrips, origin: int, dest: int, t0: int, max_rounds: int
) -> list[tuple[int, list[tuple[int, int, int, int]]]]:
    """(도착 초, [(패턴, 운행, 탄 위치, 내린 위치), ...]) 목록. 라운드(열차 수)가 늘어나는 순.

    `origin`과 `dest`, 아래의 `stop`은 모두 자리 번호다(`DayTrips.places`).

    직전 라운드에 더 빨라진 자리에서만 새로 탄다. 그 전에 닿은 자리에서 타는 열차는 앞 라운드에서
    이미 보았고, 운행은 서로 앞지르지 않으므로 다시 보아도 더 빨라지지 않는다.
    거기서 쉬지 않고 가도 `dest`에 이미 찾은 것보다 늦는 자리는 버린다.
    """
    least = day.least_seconds_to(dest)
    best = [UNREACHED] * len(day.places)
    best[origin] = t0
    arrivals = best[:]  # 직전 라운드까지의 도착
    parents: dict[int, _Parent] = {}
    by_round: list[dict[int, _Parent]] = [{}]  # 라운드마다 그때까지의 승차 기록(되짚기용)
    marked = {origin}
    found: list[tuple[int, list[tuple[int, int, int, int]]]] = []
    for k in range(1, max_rounds + 1):
        bound = best[dest]
        marked = {stop for stop in marked if arrivals[stop] + least[stop] < bound}
        queue: dict[int, int] = {}
        for stop in marked:
            for p, pos in day.patterns_at(stop):
                if pos < queue.get(p, UNREACHED):
                    queue[p] = pos
        current = arrivals[:]
        new_parents = dict(parents)
        boardable, marked = marked, set()
        for p, start in queue.items():
            # 요청 시간의 대부분을 쓰는 곳이라 `Pattern`의 함수를 부르지 않고 배열을 바로 읽는다.
            pattern = day.patterns[p]
            stops, arrs, deps = day.place_stops[p], pattern.arrs, pattern.deps
            trip = none = pattern.n_trips  # 아직 타지 않음
            board = -1
            for pos in range(start, len(stops)):
                stop = stops[pos]
                if trip != none:
                    a = arrs[pos][trip]
                    if a + least[stop] < bound and a < best[stop]:
                        best[stop] = current[stop] = a
                        new_parents[stop] = (k, p, trip, board, pos)
                        marked.add(stop)
                        if stop == dest:
                            bound = a
                # `last_board` 뒤는 내리기만 하는 역(6호선 응암 순환)
                if stop in boardable and pos <= pattern.last_board:
                    earliest = bisect_left(deps[pos], arrivals[stop], 0, trip)
                    if earliest < trip:
                        trip, board = earliest, pos
        arrivals, parents = current, new_parents
        by_round.append(new_parents)
        if dest in marked:
            found.append((arrivals[dest], _backtrack(day, by_round, dest, k)))
        if not marked:
            break
    return found


def _backtrack(
    day: DayTrips, by_round: list[dict[int, _Parent]], dest: int, k: int
) -> list[tuple[int, int, int, int]]:
    """라운드 k의 도착에서 거꾸로. 탄 역은 그 승차가 쓴 직전 라운드의 기록으로 되짚는다
    (같은 라운드에 그 역의 도착이 더 빨라져 기록이 바뀌었을 수 있다)."""
    rides = []
    stop = dest
    while k > 0 and stop in by_round[k]:
        rec_round, p, trip, board, alight = by_round[k][stop]
        rides.append((p, trip, board, alight))
        stop = day.places[day.patterns[p].stops[board]]
        k = rec_round - 1
    rides.reverse()
    return rides


FOLLOWING = 2  # 고른 열차를 포함해 보여 줄 출발 수


def _later_runs(
    day: DayTrips, leg: tuple[int, int, int, int]
) -> Iterator[tuple[int, int, int, int]]:
    """`leg`보다 늦게 떠나 같은 두 역을 잇는 같은 노선·방향의 운행. 패턴마다 첫 운행 하나씩.

    종착역이나 서는 역이 다르면(4호선 불암산행과 진접행) 패턴이 다르므로 모든 패턴을 본다.
    """
    p, trip, board, alight = leg
    chosen = day.patterns[p]
    leaves = chosen.dep(trip, board)
    for q, start in day.patterns_at(chosen.stops[board]):
        pattern = day.patterns[q]
        if pattern.line != chosen.line or pattern.direction != chosen.direction:
            continue
        later = range(start + 1, len(pattern.stops))
        end = next((k for k in later if pattern.stops[k] == chosen.stops[alight]), None)
        first = pattern.earliest_trip(start, leaves + 1)
        if end is not None and first is not None:
            yield q, first, start, end


def _latest_boarding(
    day: DayTrips, legs: list[tuple[int, int, int, int]]
) -> list[tuple[int, int, int, int]]:
    """도착은 그대로 두고, 앞 구간들을 다음 구간에 대어 가는 가장 늦은 열차로 다시 고른다.

    RAPTOR는 탈 수 있는 가장 이른 열차를 고르므로, 그대로 두면 필요보다 일찍 나가 환승역에서
    기다리라고 안내한다(최종 리뷰). 한 패턴의 운행은 앞지르지 않으므로 뒤 운행일수록 늦게 닿는다.
    다음 구간이 번호만 바뀐 같은 열차인 것이 있으면 그 가운데서 고른다(갈아타지 않게).
    다음 열차를 더 가서 타면 더 늦게 나가도 될 때는 갈아타는 역도 옮긴다(`_board_ahead`).
    """
    legs = list(legs)
    for i in range(len(legs) - 2, -1, -1):
        np_, ntrip, nboard, _ = legs[i + 1]
        catch = day.patterns[np_].dep(ntrip, nboard)
        in_time = [legs[i]]
        for p, trip, board, alight in _later_runs(day, legs[i]):
            pattern = day.patterns[p]
            while trip < pattern.n_trips and pattern.arr(trip, alight) <= catch:
                in_time.append((p, trip, board, alight))
                trip += 1
        keys = [
            (_same_train(day, leg, legs[i + 1]), day.patterns[leg[0]].dep(leg[1], leg[2]))
            for leg in in_time
        ]
        legs[i] = in_time[keys.index(max(keys))]
        if not _same_train(day, legs[i], legs[i + 1]):
            legs[i], legs[i + 1] = _board_ahead(day, legs[i], legs[i + 1])
    return legs


def _board_ahead(
    day: DayTrips, leg: tuple[int, int, int, int], following: tuple[int, int, int, int]
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """뒤 구간의 열차를 더 뒤의 역에서 타면 앞 구간을 더 늦게 떠나도 되는지 본다.

    RAPTOR는 한 열차를 탈 수 있는 첫 역에서 태우므로, 급행을 타러 앞 역으로 되돌아가기도 한다
    (둔촌오륜 → 중앙보훈병원 → 급행. 올림픽공원에서 같은 급행을 탄다).
    """
    p, trip, board, _ = leg
    np_, ntrip, nboard, nalight = following
    target = day.patterns[np_]
    ahead = {
        day.places[target.stops[pos]]: pos
        for pos in range(nboard + 1, min(nalight, target.last_board + 1))
    }
    origin = day.patterns[p].stops[board]
    latest = day.patterns[p].dep(trip, board)
    for q, start in day.patterns_at(origin):
        pattern = day.patterns[q]
        for pos in range(start + 1, len(pattern.stops)):
            at = ahead.get(day.places[pattern.stops[pos]])
            if at is None:
                continue
            t = pattern.latest_trip(pos, target.dep(ntrip, at))
            if t is not None and pattern.dep(t, start) > latest:
                latest = pattern.dep(t, start)
                leg, following = (q, t, start, pos), (np_, ntrip, at, nalight)
    return leg, following


def _departures(
    day: DayTrips, leg: tuple[int, int, int, int], start: datetime
) -> tuple[Departure, ...]:
    """고른 열차와 그다음에 떠나는 열차(모두 `FOLLOWING`대)."""
    runs = []
    for p, first, board, _ in _later_runs(day, leg):
        pattern = day.patterns[p]
        last = min(first + FOLLOWING - 1, pattern.n_trips)
        runs += [(pattern.dep(t, board), p, t) for t in range(first, last)]
    p, trip, board, _ = leg
    shown = [(day.patterns[p].dep(trip, board), p, trip), *sorted(runs)[: FOLLOWING - 1]]
    found = []
    for leaves, p, trip in shown:
        meta = day.patterns[p].trip_meta(trip)
        found.append(
            Departure(
                departs_at=start + timedelta(seconds=leaves),
                train_no=meta.train_no,
                dest=meta.dest,
                express=meta.express,
            )
        )
    return tuple(found)


def _same_train(
    day: DayTrips, leg: tuple[int, int, int, int], following: tuple[int, int, int, int]
) -> bool:
    """두 구간이 번호만 바뀐 한 열차인지(2호선 본선, 성수). 아니면 갈아타는 것이다.

    앞 운행이 거기서 끝나고 뒤 운행이 거기서 시작해야 한다. 그것만으로는 모자란다: 성수지선(1xxx)과
    1호선 광운대에서는 끝난 열차에서 내려, 거기서 떠나는 다른 열차를 탄다(2026-12-19 확인).
    """
    (p, trip, _, alight), (np_, ntrip, nboard, _) = leg, following
    before, after = day.patterns[p], day.patterns[np_]
    numbers = (before.trip_meta(trip).train_no, after.trip_meta(ntrip).train_no)
    return (
        before.line == after.line == RENUMBER_LINE
        and before.direction == after.direction
        and day.station_id(before.stops[alight]) == RENUMBER_STATION
        and alight == len(before.stops) - 1
        and nboard == 0
        and all((no or "").startswith(RENUMBER_SERIES) for no in numbers)
        and 0 <= after.dep(ntrip, nboard) - before.arr(trip, alight) <= CONTINUE_SEC
    )


def _continued(ride: Ride, rest: Ride) -> Ride:
    """번호가 바뀐 뒤의 구간까지 한 번 탄 것으로 합친다."""
    return replace(
        ride,
        alight_station=rest.alight_station,
        arrives_at=rest.arrives_at,
        stops=ride.stops + rest.stops[1:],
        estimated=ride.estimated or rest.estimated,
    )


def _to_journey(day: DayTrips, service_day: date, legs: list[tuple[int, int, int, int]]) -> Journey:
    start = datetime.combine(service_day, time(0), tzinfo=KST)
    legs = _latest_boarding(day, legs)
    rides: list[Ride] = []
    for i, (p, trip, board, alight) in enumerate(legs):
        pattern = day.patterns[p]
        meta = pattern.trip_meta(trip)
        ride = Ride(
            line=pattern.line,
            direction=pattern.direction,
            train_no=meta.train_no,
            express=meta.express,
            dest=meta.dest,
            source=meta.source,
            estimated=meta.estimated,
            board_station=day.station_id(pattern.stops[board]),
            alight_station=day.station_id(pattern.stops[alight]),
            departs_at=start + timedelta(seconds=pattern.dep(trip, board)),
            arrives_at=start + timedelta(seconds=pattern.arr(trip, alight)),
            stops=[day.station_id(s) for s in pattern.stops[board : alight + 1]],
            departures=_departures(day, legs[i], start),
        )
        if i > 0 and _same_train(day, legs[i - 1], legs[i]):
            rides[-1] = _continued(rides[-1], ride)
        else:
            rides.append(ride)
    return Journey(rides)


def _run_day(
    trips: TripsData, service_day: date, origin: str, dest: str, t0: int, max_rounds: int
) -> list[Journey]:
    day = trips.day(week_tag(service_day))
    o, d = day.stop_index(origin), day.stop_index(dest)
    if o is None or d is None:
        return []
    found = _raptor(day, day.places[o], day.places[d], t0, max_rounds)
    return [_to_journey(day, service_day, legs) for _, legs in found]


def pareto(journeys: list[Journey]) -> list[Journey]:
    """환승 횟수별 가장 이른 도착 중, 환승을 늘려도 더 빨라지지 않는 것은 뺀다. 최대 5개."""
    by_transfers: dict[int, Journey] = {}
    for j in journeys:
        kept = by_transfers.get(j.transfers)
        if kept is None or (j.arrives_at, j.departs_at) < (kept.arrives_at, kept.departs_at):
            by_transfers[j.transfers] = j
    out: list[Journey] = []
    for transfers in sorted(by_transfers):
        j = by_transfers[transfers]
        if not out or j.arrives_at < out[-1].arrives_at:
            out.append(j)
    return out[:MAX_RESULTS]


def search(
    trips: TripsData, origin: str, dest: str, depart: datetime, *, max_rounds: int = MAX_ROUNDS
) -> list[Journey]:
    """`depart` 이후 출발해 `dest`에 닿는 경로들(환승 적은 순). 못 찾으면 빈 목록."""
    if place_of(origin) == place_of(dest):
        return []
    local = depart.astimezone(KST)
    days = [day for day, _ in service_days(local)]
    found: list[Journey] = []
    for day in days:
        start = datetime.combine(day, time(0), tzinfo=KST)
        t0 = int((local - start).total_seconds())
        found += _run_day(trips, day, origin, dest, t0, max_rounds)
    if not found:
        found = _run_day(trips, days[-1] + timedelta(days=1), origin, dest, 0, max_rounds)
    return pareto(found)
