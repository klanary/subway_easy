"""역 실시간 도착(스펙 6.2, 6.5, 6.7): 서울시 응답을 호선·방향별 다음 열차 2대로 정리한다."""

import logging
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import datetime, timedelta

from app.cache.ttl_cache import TtlCache
from app.clients.seoul_subway import SeoulSubwayClient
from app.core.clock import kst_from_epoch
from app.core.errors import NotFound, UpstreamFailure
from app.models.schemas import ArrivalGroup, ArrivalsResponse, TimetableTrain, Train
from app.services.arrival_rows import ArrivalRows
from app.services.branches import BRANCH_STARTS, Branches
from app.services.every_branch import ONE_WAY_LINES, EveryBranch
from app.services.follow import Follow, find_followed
from app.services.live_train import corrected, unlisted, yet_to_leave
from app.services.measured import MeasuredData, directions
from app.services.measured_store import MeasuredStore
from app.services.normalize import bare_no, normalize_line
from app.services.position_eta import estimate_arrival
from app.services.position_service import PositionService, TrainPosition
from app.services.station_index import Station, StationIndex
from app.services.timetable_fill import (
    AT_SAME_TRAIN_SEC,
    BRANCH_LOOKAHEAD,
    TRAINS_PER_GROUP,
    TimetableFill,
    timetable_train,
)
from app.services.timetable_service import TimetableService
from app.services.towards import Towards
from app.services.trips import TripsData

logger = logging.getLogger("app.arrivals")

ARRIVALS_TTL_SEC = 20
AT_TRAINS_PER_GROUP = 4  # [시각 선택]은 시간표처럼 4대(설계 2026-11-22 §7)
AT_POSITION_WINDOW = timedelta(minutes=60)  # 이보다 먼 시각은 시간표만


def _at_train(train: Train, when: datetime, basis: str) -> Train:
    return train.model_copy(update={"message": f"{when:%H:%M} 도착 예정", "basis": basis})


class ArrivalService:
    def __init__(
        self,
        client: SeoulSubwayClient,
        index: StationIndex,
        cache: TtlCache[list[dict]],
        clock: Callable[[], float],
        timetable: TimetableService,
        positions: PositionService,
        measured: MeasuredStore,
        now_lines: frozenset[str],
        at_lines: frozenset[str],
        first_lines: frozenset[str],
    ):
        self._at_lines = at_lines
        # 열차 위치 계산(설계 2026-11-22): now_lines 노선의 열차만 위치와 운행표로 바로잡는다.
        self._positions = positions
        self._measured = measured
        self._now_lines = now_lines
        self._first_lines = first_lines
        self._client = client
        self._index = index
        self._cache = cache
        self._clock = clock
        self._branches = Branches(index)
        self._rows = ArrivalRows(index, measured)
        self._fill = TimetableFill(index, timetable, self._branches)
        self._towards = Towards(index, measured)
        self.every_branch = EveryBranch(self._fill, self._towards)

    async def get_arrivals(
        self,
        station_id: str,
        line: str | None = None,
        towards: str | None = None,
        *,
        at: datetime | None = None,
        reach_sec: int | None = None,
        follow: Follow | None = None,
    ) -> tuple[ArrivalsResponse, str]:
        """두 번째 값은 캐시 상태(hit·miss·stale)다. `at`이 지금 이전이면 지금으로 본다.

        `reach_sec`(통학 알림)을 주면 그만큼 뒤에 오는 열차가 나올 때까지 이어서 보인다.
        `follow`(고른 열차)를 주면 그 열차가 언제 오는지도 답한다.

        실시간 도착 API가 죽으면 시간표로 답한다. 시간표로도 보일 열차가 없을 때만 그 오류를 낸다.
        """
        station = self._index.get(station_id) or self._index.resolve(station_id)
        if station is None:
            raise NotFound()
        now = kst_from_epoch(self._clock())
        if at is not None and at > now:
            return await self._arrivals_at(station, line, at, now)
        failure: UpstreamFailure | None = None
        try:
            answers, cached = await self._fetch_answers(station)
        except UpstreamFailure as e:
            logger.warning("실시간 실패, 시간표로 답한다 %s: %s", station.id, type(e).__name__)
            answers, cached, failure = [], None, e
        wanted = normalize_line(line) if line else None
        # 자르기 전에 바로잡아 다시 정렬한다(앞당겨진 세 번째 열차도 보이게). 묻지 않은 호선은
        # 위치를 받지 않도록 호선을 먼저 거른다(최종 리뷰 사소한 것).
        groups = self._rows.groups(answers, station, kst_from_epoch(self._clock()))
        if wanted:
            groups = [g for g in groups if g.line == wanted]
        groups = await self._corrected(groups, station)
        # 호선을 거른 뒤에 채운다: 묻지 않은 호선의 시간표는 부르지 않는다.
        groups += self._fill.missing(groups, station, wanted, kst_from_epoch(self._clock()))
        if towards:
            named = [g for g in groups if self._towards.matches(g, station, towards, wanted)]
            groups = named or self._towards.passing(groups, station, towards)
        # 자르기 전에 찾는다: 고른 열차는 세 번째 뒤에 있을 수 있다.
        chosen = None
        if follow is not None:
            first = groups[0] if groups else None
            chosen = find_followed(
                first.line if first else wanted or "", first.trains if first else [], follow, now
            )
        # 방면을 고른 뒤에 자른다: 앞의 두 대가 다른 지선 열차일 수 있다.
        if reach_sec is None and not towards:
            groups = self._show_every_branch(groups, station, now)
        elif reach_sec is None:
            groups = [g.model_copy(update={"trains": g.trains[:TRAINS_PER_GROUP]}) for g in groups]
        else:
            groups = [self._reach(g, station, towards, now, reach_sec) for g in groups]
        if failure is not None and not any(g.trains for g in groups):
            raise failure  # 열차가 없는 것처럼 보이지 않게 한다
        groups = [self._with_neighbors(g, station) for g in groups]
        response = ArrivalsResponse(
            station_id=station.id,
            updated_at=kst_from_epoch(cached.fetched_at) if cached else now,
            stale=cached.stale if cached else False,
            groups=groups,
            chosen=chosen,
        )
        return response, cached.status if cached else "miss"

    def _show_every_branch(
        self, groups: list[ArrivalGroup], station: Station, now: datetime
    ) -> list[ArrivalGroup]:
        """묶음마다 두 대로 자르고, 갈라지는 방향에는 빠진 행선지의 첫 열차를 더한다."""
        out = [g.model_copy(update={"trains": g.trains[:TRAINS_PER_GROUP]}) for g in groups]
        ways: dict[tuple[str, str], list[int]] = {}
        for i, g in enumerate(groups):
            # 이 역에서 출발하는 지선(성수·신도림)은 이미 묶음이 따로 있다
            if g.direction in directions(g.line) and not self._branches.starts_here(g, station):
                ways.setdefault((g.line, g.direction), []).append(i)
        for (line, direction), at in ways.items():
            shown = [t for i in at for t in out[i].trains]
            waiting = [t for i in at for t in groups[i].trains[TRAINS_PER_GROUP:]]
            waiting.sort(key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0))
            for train in self.every_branch.extra(station, line, direction, shown, waiting, now):
                # 갈라지는 역(강동)의 실시간은 방면마다 묶음이 다르다. 없으면 만든다.
                home = next((i for i in at if self._fits(out[i], station, train)), None)
                if home is None:
                    home = len(out)
                    at.append(home)
                    out.append(
                        ArrivalGroup(
                            line=line,
                            direction=direction,
                            towards=None,
                            trains=[],
                            source="realtime" if train.basis == "position" else train.basis,
                        )
                    )
                trains = [*out[home].trains, train]
                trains.sort(key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0))
                out[home] = out[home].model_copy(update={"trains": trains})
        return [self._unmixed(g, station) for g in out]

    def _unmixed(self, group: ArrivalGroup, station: Station) -> ArrivalGroup:
        """그 방면으로 가지 않는 열차가 섞이면 방면을 지운다(강동 "길동 방면"의 마천행)."""
        if not group.towards or self._branches.starts_here(group, station):
            return group
        some, every = self._going(group, station, group.towards)
        return group.model_copy(update={"towards": None}) if some and not every else group

    def _fits(self, group: ArrivalGroup, station: Station, train: Train) -> bool:
        """그 묶음의 방면으로 가는 열차인지. 방면을 모르면 방향만 같으면 된다."""
        if not group.towards or not self._going(group, station, group.towards)[0]:
            return True  # 시간표 묶음이거나, 방면이 운행표에 빠진 역이다(대곡)
        return self._passes(group, station, train.destination or "", group.towards)

    async def _arrivals_at(
        self, station: Station, line: str | None, at: datetime, now: datetime
    ) -> tuple[ArrivalsResponse, str]:
        """[시각 선택](설계 2026-11-22 §7).

        60분 안이면 방향마다 ① 도착 API의 초 단위 열차 ② 켠 노선의 열차 위치 계산
        ③ 모자라면 시간표 순으로 4대. 60분 넘으면 시간표만.
        지선이 갈라지는 방향(성수·신도림)은 본선 묶음 다음에 지선 묶음을 따로 둔다.
        """
        wanted = normalize_line(line) if line else None
        lines = [x for x in station.lines if wanted is None or x == wanted]
        status, stale, fetched_at = "miss", False, self._clock()
        picked: dict[tuple[str, str, bool], list[tuple[datetime, Train]]] = {}
        towards_of: dict[tuple[str, str], str | None] = {}
        exact_nos: dict[tuple[str, str], set[str]] = {}
        if at - now <= AT_POSITION_WINDOW:
            try:
                answers, cached = await self._fetch_answers(station)
            except UpstreamFailure as e:
                # 실시간 도착 API가 죽어도 [시각 선택]은 위치 계산·시간표로 답한다(최종 리뷰)
                logger.warning("시각 선택 실시간 실패 %s: %s", station.id, type(e).__name__)
                answers, cached = [], None
            if cached is not None:
                status, stale, fetched_at = cached.status, cached.stale, cached.fetched_at
            for group in self._rows.groups(answers, station, kst_from_epoch(self._clock())):
                if group.line not in lines or group.direction is None:
                    continue
                key = (group.line, group.direction)
                on_branch = self._branches.starts_here(group, station)
                if not on_branch:
                    towards_of.setdefault(key, group.towards)
                for train in group.trains:
                    if train.exact and train.remaining_sec is not None:
                        # 고른 시각 전에 오는 열차도 번호를 기억한다: 위치 계산으로 다시 나오지 않게
                        exact_nos.setdefault(key, set()).add(bare_no(train.train_no))
                        when = now + timedelta(seconds=train.remaining_sec)
                        if when >= at:
                            picked.setdefault((*key, on_branch), []).append(
                                (when, _at_train(train, when, "realtime"))
                            )
            await self._pick_positions(picked, station, lines, at, now, exact_nos)
        groups = []
        for x in lines:
            if not StationIndex.realtime_supported(x):
                groups.append(
                    ArrivalGroup(line=x, direction=None, towards=None, trains=[], source="none")
                )
                continue
            for d in directions(x):
                for on_branch in self._branches.parts(station, x, d):
                    trains = picked.get((x, d, on_branch), [])
                    group = self._at_group(station, x, d, on_branch, at, now, trains)
                    if group is not None:
                        towards = (
                            BRANCH_STARTS[(station.id, x)] if on_branch else towards_of.get((x, d))
                        )
                        named = group.model_copy(update={"towards": towards})
                        groups.append(self._unmixed(named, station))
        groups = [self._with_neighbors(g, station) for g in groups]
        response = ArrivalsResponse(
            station_id=station.id,
            updated_at=kst_from_epoch(fetched_at),
            stale=stale,
            groups=groups,
        )
        return response, status

    async def _pick_positions(
        self,
        picked: dict[tuple[str, str, bool], list[tuple[datetime, Train]]],
        station: Station,
        lines: list[str],
        at: datetime,
        now: datetime,
        exact_nos: dict[tuple[str, str], set[str]],
    ) -> None:
        """켠 노선의 열차 위치로 계산한 도착(고른 시각 이후)을 더한다.

        실시간 칸과 같은 열차는 뺀다.
        """
        data, trips = self._measured.current(), self._measured.current_trips()
        if data is None or trips is None:
            return
        for x in lines:
            if x not in self._at_lines:
                continue
            for pos in await self._positions.positions(x):
                on_branch = self._branches.on_branch(station, x, pos.direction, pos.dest_name)
                key = (x, pos.direction, on_branch)
                taken = exact_nos.get(key[:2], set()) | {
                    bare_no(t.train_no) for _, t in picked.get(key, [])
                }
                if bare_no(pos.train_no) in taken:
                    continue
                when = estimate_arrival(pos, station.id, trips=trips, measured=data, now=now)
                if when is None or when < at:
                    continue
                train = Train(
                    destination=pos.dest_name,
                    remaining_sec=int((when - now).total_seconds()),
                    message="",
                    is_last=pos.last,
                    is_express=pos.express,
                    train_no=pos.train_no,
                )
                picked.setdefault(key, []).append((when, _at_train(train, when, "position")))

    def _at_group(
        self,
        station: Station,
        line: str,
        direction: str,
        on_branch: bool,
        at: datetime,
        now: datetime,
        picked: list[tuple[datetime, Train]],
    ) -> ArrivalGroup | None:
        chosen = sorted(picked, key=lambda p: p[0])[:AT_TRAINS_PER_GROUP]
        found: list[TimetableTrain] = []
        if len(chosen) < AT_TRAINS_PER_GROUP:
            count = AT_TRAINS_PER_GROUP + len(chosen)
            found = self._fill.departures(station, line, direction, on_branch, at, count)
            for t in self._fill.not_live(found, list(chosen)):
                chosen.append((t.departs_at, timetable_train(t, now)))
            chosen = sorted(chosen, key=lambda p: p[0])[:AT_TRAINS_PER_GROUP]
        if not chosen:
            return None
        if not on_branch:
            shown = [t for _, t in chosen]
            seen = {id(t) for t in shown}
            waiting = [t for _, t in sorted(picked, key=lambda p: p[0]) if id(t) not in seen]
            for t in self.every_branch.extra(station, line, direction, shown, waiting, now):
                chosen.append((now + timedelta(seconds=t.remaining_sec or 0), t))
            chosen.sort(key=lambda p: p[0])
        live = any(t.basis in ("realtime", "position") for _, t in chosen)
        source = (
            "realtime"
            if live
            else ("measured" if found and found[0].source == "measured" else "timetable")
        )
        return ArrivalGroup(
            line=line,
            direction=direction,
            towards=None,
            trains=[t for _, t in chosen],
            source=source,
        )

    async def _fetch_answers(self, station: Station):
        """실시간 도착 응답(노선 전용 조회 이름 포함)과 기본 조회의 캐시 결과."""
        # 같은 조회 이름을 쓰는 역(양평)은 한 번만 부르도록 조회 이름을 캐시 키로 쓴다.
        queries = self._index.realtime_queries(station)
        base_name = queries[0][0]
        cached = await self._cache.get_or_fetch(
            base_name, lambda: self._client.fetch_arrivals(base_name)
        )
        answers = [(base_name, queries[0][1], cached.value)]
        for name, lines in queries[1:]:
            # 노선 전용 이름(서울역 GTX-A 등)은 실패해도 나머지 노선은 보인다.
            try:
                extra = await self._cache.get_or_fetch(
                    name, lambda n=name: self._client.fetch_arrivals(n)
                )
            except UpstreamFailure as e:
                logger.warning("노선 전용 조회 실패 %s: %s", name, e)
                continue
            answers.append((name, lines, extra.value))
        return answers, cached

    async def _corrected(self, groups: list[ArrivalGroup], station: Station) -> list[ArrivalGroup]:
        """켠 노선의 열차를 위치와 운행표로 바로잡고, 도착 API가 빠뜨린 열차를 채운다.

        탈 열차가 없는 묶음은 뺀다.
        """
        data, trips = self._measured.current(), self._measured.current_trips()
        if data is None or trips is None:
            return groups
        now = kst_from_epoch(self._clock())
        known: dict[tuple[str, str | None], set[str]] = {}  # 도착 API가 말한 열차 번호
        for g in groups:
            numbers = known.setdefault((g.line, g.direction), set())
            numbers |= {bare_no(t.train_no) for t in g.trains}
        # (호선, 방향) → 열차 번호 → 지금 달리는 열차. 위치는 호선마다 한 번만 읽는다.
        running: dict[tuple[str, str], dict[str, TrainPosition]] = defaultdict(dict)
        for line in {g.line for g in groups if g.direction} & self._now_lines:
            for pos in await self._positions.positions(line):
                running[line, pos.direction][bare_no(pos.train_no)] = pos
        out = []
        for group in groups:
            if group.line not in self._now_lines or group.direction is None:
                out.append(group)
                continue
            way = group.line, group.direction
            trains = []
            for train in group.trains:
                at = train.current_station
                fixed = corrected(
                    train,
                    station.id,
                    *way,
                    here.id if at and (here := self._index.resolve(at, group.line)) else None,
                    running[way].get(bare_no(train.train_no)),
                    trips=trips,
                    measured=data,
                    now=now,
                    keep_seconds=group.line not in self._first_lines,
                )
                if fixed is not None:
                    trains.append(fixed)
            trains += self._on_the_way(
                group, station, trains, known[way], running[way], trips, data, now
            )
            seen = known[way] | running[way].keys()
            trains += self._yet_to_leave(group, station, trains, seen, trips, now)
            if trains:
                trains.sort(key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0))
                out.append(group.model_copy(update={"trains": trains}))
        return out

    def _on_the_way(
        self,
        group: ArrivalGroup,
        station: Station,
        listed: list[Train],
        known: set[str],
        running: dict[str, TrainPosition],
        trips: TripsData,
        data: MeasuredData,
        now: datetime,
    ) -> list[Train]:
        """도착 API가 빠뜨린, 이리로 달려오는 열차.

        도착 API가 말한 마지막 열차(`listed`)까지만 준다. 두 대가 안 되면 두 대까지 채운다.
        `known`은 도착 API가 말한 열차 번호다. 채운 열차의 번호도 여기에 더한다.
        """
        line, direction = group.line, group.direction or ""
        on_branch = self._branches.starts_here(group, station)
        found = []
        for number, pos in running.items():
            if number in known:
                continue
            if self._branches.on_branch(station, line, direction, pos.dest_name) != on_branch:
                continue
            train = unlisted(pos, station.id, trips=trips, measured=data, now=now)
            if train is None or not self._fits(group, station, train):
                continue
            place = self._index.get(pos.station_id)
            train.current_station = place.name if place else None
            found.append(train)
        found.sort(key=lambda t: t.remaining_sec or 0)
        last = max((t.remaining_sec or 0 for t in listed), default=0)
        missing = max(0, TRAINS_PER_GROUP - len(listed))
        found = [t for i, t in enumerate(found) if i < missing or (t.remaining_sec or 0) <= last]
        known |= {bare_no(t.train_no) for t in found}
        return found

    def _yet_to_leave(
        self,
        group: ArrivalGroup,
        station: Station,
        coming: list[Train],
        seen: set[str],
        trips: TripsData,
        now: datetime,
    ) -> list[Train]:
        """아직 첫 역을 떠나지 않은 시간표 열차 가운데 `coming`의 두 번째보다 먼저 올 것.

        `seen`은 도착 API나 위치에 있는 열차 번호다.
        """
        live = [
            (now + timedelta(seconds=t.remaining_sec), t)
            for t in coming
            if t.remaining_sec is not None
        ]
        live.sort(key=lambda x: x[0])
        if not live:
            return []
        until = live[1][0] if len(live) > 1 else None
        line, direction = group.line, group.direction or ""
        on_branch = self._branches.starts_here(group, station)
        planned = self._fill.departures(station, line, direction, on_branch, now, BRANCH_LOOKAHEAD)
        found = [
            timetable_train(t, now)
            for t in self._fill.not_live(planned, live)
            if (until is None or t.departs_at < until)
            and bare_no(t.train_no) not in seen
            and yet_to_leave(line, direction, t.train_no, trips=trips, now=now)
        ]
        return [t for t in found if self._fits(group, station, t)][:TRAINS_PER_GROUP]

    def _reach(
        self,
        group: ArrivalGroup,
        station: Station,
        towards: str | None,
        now: datetime,
        reach_sec: int,
    ) -> ArrivalGroup:
        """`reach_sec` 뒤에 오는 첫 열차까지 보인다. 앞의 두 대가 그보다 이르면 시간표로 잇는다.

        배차가 짧으면 두 대 모두 걸어가는 동안 떠나, 통학 알림이 맞출 열차를 찾지 못한다.
        시간표만 있는 방향은 처음부터 다시 고른다(갈라지는 지선의 열차가 섞여 있을 수 있다).
        """
        live = group.trains if group.source == "realtime" else []
        head = live[:TRAINS_PER_GROUP]
        times = [t.remaining_sec for t in live if t.remaining_sec is not None]
        near = times[:TRAINS_PER_GROUP]
        enough = bool(near) and near[-1] >= reach_sec
        if enough or group.direction is None:
            return group.model_copy(update={"trains": head or group.trains[:TRAINS_PER_GROUP]})
        after = now + timedelta(seconds=near[-1] + AT_SAME_TRAIN_SEC if near else 0)
        on_branch = self._branches.starts_here(group, station)
        found = self._fill.departures(
            station, group.line, group.direction, on_branch, after, BRANCH_LOOKAHEAD
        )
        known = [
            (now + timedelta(seconds=t.remaining_sec), t)
            for t in live
            if t.remaining_sec is not None
        ]
        added = [
            timetable_train(t, now)
            for t in self._fill.not_live(self._towards.only(found, group, station, towards), known)
        ]
        trains = sorted(
            [*live, *added], key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0)
        )
        caught = [i for i, t in enumerate(trains) if (t.remaining_sec or 0) >= reach_sec]
        return group.model_copy(update={"trains": trains[: caught[0] + 1] if caught else trains})

    def _with_neighbors(self, group: ArrivalGroup, station: Station) -> ArrivalGroup:
        """열차가 오는 쪽 역(`StationIndex.previous`)과 가는 쪽 역을 붙인다. 모르면 비워 둔다."""
        if group.direction is None or group.direction not in directions(group.line):
            return group

        def name(station_id: str | None) -> str | None:
            found = self._index.get(station_id) if station_id else None
            # 세 역을 한 줄에 놓으므로 괄호 속 부기명(충정로(경기대입구))은 뺀다
            return re.sub(r"\(.*\)$", "", found.name) if found else station_id

        if self._branches.starts_here(group, station):
            branch = BRANCH_STARTS[(station.id, group.line)]
            return group.model_copy(update={"prev_station": None, "next_station": name(branch)})
        return group.model_copy(
            update={
                "prev_station": name(self._index.previous(station.id, group.line, group.direction)),
                "next_station": name(self._next_station(group, station)),
            }
        )

    def _next_station(self, group: ArrivalGroup, station: Station) -> str | None:
        """묶음의 열차가 모두 가는 다음 역. 여기서 서로 다른 쪽으로 갈라지면 비운다(강동)."""
        near = self._index.neighbor(station.id, group.line, group.direction or "")
        if near is None:
            return None
        some, every = self._going(group, station, near)
        if some:
            return near if every else None
        # 구로의 가산디지털단지 방면. 방면으로도 가지 않으면 운행표에 빠진 역이다(능곡·대곡).
        if group.towards and self._going(group, station, group.towards)[0]:
            return group.towards
        return near

    def _going(self, group: ArrivalGroup, station: Station, via: str) -> tuple[bool, bool]:
        """길을 아는 열차 가운데 `via`로 가는 것이 있는지, 모두 가는지."""
        if group.line in ONE_WAY_LINES:
            return True, True
        ends = {t.destination for t in group.trains if t.destination}
        going = [
            self._passes(group, station, d, via) for d in ends if self._passes(group, station, d, d)
        ]
        return any(going), all(going)

    def _passes(self, group: ArrivalGroup, station: Station, destination: str, via: str) -> bool:
        return self._towards.passes(station, group.line, group.direction or "", destination, via)
