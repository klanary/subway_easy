"""역 실시간 도착(스펙 6.2, 6.5, 6.7): 서울시 응답을 호선·방향별 다음 열차 2대로 정리한다."""

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, time, timedelta

from app.cache.ttl_cache import TtlCache
from app.clients.seoul_subway import SeoulSubwayClient
from app.core.clock import KST, kst_from_epoch
from app.core.errors import NotFound, UpstreamFailure
from app.models.schemas import ArrivalGroup, ArrivalsResponse, TimetableTrain, Train
from app.services.measured_store import MeasuredStore
from app.services.normalize import SUBWAY_ID_TO_LINE, arrival_direction, normalize_line
from app.services.position_eta import estimate_arrival
from app.services.position_service import PositionService
from app.services.raptor import RENUMBER_LINE, RENUMBER_SERIES, RENUMBER_STATION
from app.services.remaining_time import (
    compute_remaining_sec,
    has_exact_seconds,
    is_departed,
    is_express,
    is_last,
    is_stale,
    parse_train_line_nm,
)
from app.services.station_index import NEXT_STATION_FIXES, Station, StationIndex
from app.services.stop_order import goes_via
from app.services.timetable import service_days
from app.services.timetable_service import TimetableService
from app.services.trips import DayTrips, TripsData

logger = logging.getLogger("app.arrivals")

ARRIVALS_TTL_SEC = 20
TRAINS_PER_GROUP = 2
# [지금]은 이보다 오래된 위치를 쓰지 않는다(문구 어림이 더 낫다, 최종 리뷰 사소한 것).
NOW_POSITION_MAX_AGE_SEC = 120
AT_TRAINS_PER_GROUP = 4  # [시각 선택]은 시간표처럼 4대(설계 2026-11-22 §7)
AT_POSITION_WINDOW = timedelta(minutes=60)  # 이보다 먼 시각은 시간표만
# 시간표 열차가 실시간·위치 열차와 이만큼 안이면 같은 열차로 보고 뺀다.
# 그 사이의 시간표 열차는 남긴다(최종 리뷰).
AT_SAME_TRAIN_SEC = 90
# 배차가 길면 시간표가 실시간보다 이만큼 늦어도 같은 열차일 수 있다(2026-12-23 정자, 107초).
# 배차의 1/3까지만 넓혀, 바로 뒤따르는 다른 열차를 지우지 않는다.
SAME_TRAIN_MAX_SEC = 180
SAME_TRAIN_HEADWAY_SHARE = 1 / 3
SAME_NUMBER_SEC = 600  # 번호가 같으면 이만큼 늦거나 일러도 같은 열차다
# (역, 호선) → 그 역을 지나지 않는 행선지. 서울시 관리자 안내: 경의중앙선 서울역·신촌 지선에
# 덕소·팔당·용문·지평·청량리·용산행 본선 열차가 섞여 온다(2026-11-22 실제 응답으로도 확인).
_GYEONGUI_MAINLINE = frozenset({"덕소", "팔당", "용문", "지평", "청량리", "용산"})
BRANCH_SKIP: dict[tuple[str, str], frozenset[str]] = {
    ("서울", "경의중앙선"): _GYEONGUI_MAINLINE,
    ("신촌", "경의중앙선"): _GYEONGUI_MAINLINE,
}
# (역, 호선) → 이 역에서 갈라지는 지선의 첫 역. 지선 열차는 본선과 같은 방향 이름을 써서
# 방향만으로는 다음 역을 알 수 없다(성수지선 용답, 까치산지선 도림천). 이 역에서 출발하는
# 열차라 이전 역은 없다.
BRANCH_STARTS: dict[tuple[str, str], str] = {
    ("성수", "2호선"): "용답",
    ("신도림", "2호선"): "도림천",
}
# 그 지선 열차의 방향과 행선지. 실시간에는 이 열차가 오지 않아(2026-12-18·22) 시간표로 채운다.
BRANCH_TRAINS: dict[tuple[str, str], tuple[str, str]] = {
    ("성수", "2호선"): ("외선", "신설동"),
    ("신도림", "2호선"): ("내선", "까치산"),
}
BRANCH_LOOKAHEAD = 40  # 본선과 지선이 섞인 시간표에서 이만큼 받아 가른다(지선은 10~20분 간격)
# 2호선 본선은 모두 "성수행"이고 성수에서 번호만 바꾸어 계속 달린다. 운행표에서 그 번호가 성수에
# 닿은 뒤 이만큼 안에 떠나는 본선 운행이 없으면 정말 끝나는 열차로 본다. 이어지는 운행은 2분 안에
# 떠난다. 낮에 차고로 들어가는 열차는 다음 출발까지 6분 이하, 막차 무렵 끝나는 열차는 8분 이상이다
# (2026-12-22 운행표). 낮에 끝나는 열차는 간격이 아니라 아래의 번호로 가린다.
LOOP_FOLLOWED_WITHIN_SEC = 420
# 성수에서 끝나 차고로 들어가는 운행은 실시간 번호의 첫 자리가 6이다. 12-18~22 닷새 동안 운행표에서
# 낮에 이어지는 출발이 없는 92대가 모두 6이었고, 다른 숫자로 끝난 것은 자정 뒤의 막차뿐이었다.
LOOP_ENDS_PREFIX = "6"
# 번호로 찾은 도착이 예상 도착과 이보다 멀면 다른 날의 운행이다.
LOOP_SAME_RUN_SEC = 3600
# 번호로 못 찾으면 예상 도착의 앞뒤 이만큼 안에 떠나는 본선 운행이 있는지 본다.
LOOP_DEPARTS_WITHIN_SEC = 240
# 실시간에는 오지만 운행표에 없는 행선지 → 그 열차가 지나는 길에서 운행표에 있는 마지막 역
# (2026-12-18 밤·12-19 낮 전 역 응답).
ENDS_OUTSIDE_TRIPS: dict[tuple[str, str, str], str] = {
    ("1호선", "하행", "광명"): "금천구청",
    ("4호선", "상행", "별내별가람"): "불암산",
    ("4호선", "상행", "오남"): "불암산",
    ("4호선", "상행", "진접"): "불암산",
    ("경의중앙선", "상행", "능곡"): "행신",
    ("경의중앙선", "상행", "대곡"): "행신",
    ("서해선", "상행", "일산"): "대곡",
}
FILL_BUDGET_SEC = 3.0  # 시간표 대체 전체에 쓰는 시간 상한


def directions(line: str) -> tuple[str, str]:
    """2호선은 내선·외선, 그 밖은 상행·하행(서울시 실시간 updnLine 표기)."""
    return ("내선", "외선") if line == "2호선" else ("상행", "하행")


def readable(name: str | None) -> str | None:
    """글자(한글·영문)가 없는 행선지("-2" 등, 2026-11-13 밤 실제 응답)는 모르는 것으로 본다."""
    if name and re.search(r"[가-힣A-Za-z]", name):
        return name
    return None


def timetable_train(t: TimetableTrain, now: datetime, basis: str = "timetable") -> Train:
    return Train(
        basis=basis,
        destination=t.destination,
        remaining_sec=max(0, int((t.departs_at - now).total_seconds())),
        message=f"{t.departs_at:%H:%M} 출발",
        is_last=False,
        is_express=t.is_express,
        train_no=t.train_no,
    )


def _bare_no(train_no: str | None) -> str:
    """도착 API와 위치 API의 열차 번호를 앞 0을 떼고 견준다("0145" = "145")."""
    return (train_no or "").lstrip("0")


def _at_train(train: Train, when: datetime, basis: str) -> Train:
    return train.model_copy(update={"message": f"{when:%H:%M} 도착 예정", "basis": basis})


class ArrivalService:
    def __init__(
        self,
        client: SeoulSubwayClient,
        index: StationIndex,
        cache: TtlCache[list[dict]],
        clock: Callable[[], float],
        timetable: TimetableService | None = None,
        positions: PositionService | None = None,
        measured: MeasuredStore | None = None,
        now_lines: frozenset[str] = frozenset(),
        at_lines: frozenset[str] = frozenset(),
    ):
        self._at_lines = at_lines
        self._timetable = timetable
        # 열차 위치 계산(설계 2026-11-22): now_lines 노선의 barvlDt 0 열차만 위치로 바꾼다.
        self._positions = positions
        self._measured = measured
        self._now_lines = now_lines
        self._client = client
        self._index = index
        self._cache = cache
        self._clock = clock

    async def get_arrivals(
        self,
        station_id: str,
        line: str | None = None,
        towards: str | None = None,
        *,
        at: datetime | None = None,
        reach_sec: int | None = None,
    ) -> tuple[ArrivalsResponse, str]:
        """두 번째 값은 캐시 상태(hit·miss·stale)다. `at`이 지금 이전이면 지금으로 본다.

        `reach_sec`(통학 알림)을 주면 그만큼 뒤에 오는 열차가 나올 때까지 이어서 보인다.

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
        # 자르기 전에 위치로 고쳐 다시 정렬한다(앞당겨진 세 번째 열차도 보이게). 묻지 않은 호선은
        # 위치를 받지 않도록 호선을 먼저 거른다(최종 리뷰 사소한 것).
        groups = self._group(answers, station, limit=None)
        if wanted:
            groups = [g for g in groups if g.line == wanted]
        groups = await self._apply_positions(groups, station)
        # 호선을 거른 뒤에 채운다: 묻지 않은 호선의 시간표는 부르지 않는다.
        groups += await self._fill_missing(groups, station, wanted)
        if towards:
            named = [g for g in groups if self._heads_towards(g, station, towards, wanted)]
            groups = named or self._passing(groups, station, towards)
        # 방면을 고른 뒤에 자른다: 앞의 두 대가 다른 지선 열차일 수 있다.
        if reach_sec is None:
            groups = [g.model_copy(update={"trains": g.trains[:TRAINS_PER_GROUP]}) for g in groups]
        else:
            groups = await asyncio.gather(
                *(self._reach(g, station, towards, now, reach_sec) for g in groups)
            )
        if failure is not None and not any(g.trains for g in groups):
            raise failure  # 열차가 없는 것처럼 보이지 않게 한다
        groups = [self._with_neighbors(g, station) for g in groups]
        response = ArrivalsResponse(
            station_id=station.id,
            updated_at=kst_from_epoch(cached.fetched_at) if cached else now,
            stale=cached.stale if cached else False,
            groups=groups,
        )
        return response, cached.status if cached else "miss"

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
            for group in self._group(answers, station, limit=None):
                if group.line not in lines or group.direction is None:
                    continue
                key = (group.line, group.direction)
                on_branch = self._is_branch_start(group, station)
                if not on_branch:
                    towards_of.setdefault(key, group.towards)
                for train in group.trains:
                    if train.exact and train.remaining_sec is not None:
                        # 고른 시각 전에 오는 열차도 번호를 기억한다: 위치 계산으로 다시 나오지 않게
                        exact_nos.setdefault(key, set()).add(_bare_no(train.train_no))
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
                for on_branch in (False, True) if self._splits(station, x, d) else (False,):
                    trains = picked.get((x, d, on_branch), [])
                    group = await self._at_group(station, x, d, on_branch, at, now, trains)
                    if group is not None:
                        towards = (
                            BRANCH_STARTS[(station.id, x)] if on_branch else towards_of.get((x, d))
                        )
                        groups.append(group.model_copy(update={"towards": towards}))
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
        if self._positions is None or self._measured is None:
            return
        data, trips = self._measured.current(), self._measured.current_trips()
        if data is None or trips is None:
            return
        for x in lines:
            if x not in self._at_lines:
                continue
            for pos in await self._positions.positions(x):
                on_branch = self._on_branch(station, x, pos.direction, pos.dest_name)
                key = (x, pos.direction, on_branch)
                taken = exact_nos.get(key[:2], set()) | {
                    _bare_no(t.train_no) for _, t in picked.get(key, [])
                }
                if _bare_no(pos.train_no) in taken:
                    continue
                when = estimate_arrival(pos, station.id, trips=trips, measured=data, now=now)
                if when is None or when < at:
                    continue
                train = Train(
                    destination=pos.dest_name,
                    remaining_sec=int((when - now).total_seconds()),
                    message="",
                    is_last=False,
                    is_express=pos.express,
                    train_no=pos.train_no,
                )
                picked.setdefault(key, []).append((when, _at_train(train, when, "position")))

    async def _at_group(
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
        if len(chosen) < AT_TRAINS_PER_GROUP and self._timetable is not None:
            try:
                count = AT_TRAINS_PER_GROUP + len(chosen)
                found = await self._departures(station, line, direction, on_branch, at, count)
            except UpstreamFailure as e:
                logger.warning("시간표 실패 %s %s: %s", line, direction, e)
            for t in self._not_live(found, list(chosen)):
                basis = "measured" if t.source == "measured" else "timetable"
                chosen.append((t.departs_at, timetable_train(t, now, basis)))
            chosen = sorted(chosen, key=lambda p: p[0])[:AT_TRAINS_PER_GROUP]
        if not chosen:
            return None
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

    def _group(
        self,
        answers: list[tuple[str, frozenset[str] | None, list[dict]]],
        station: Station,
        limit: int | None = TRAINS_PER_GROUP,
    ) -> list[ArrivalGroup]:
        now = kst_from_epoch(self._clock())
        own_lines = set(station.lines) if self._index.shares_api_name(station) else None
        grouped: dict[tuple[str, str, str | None], list[Train]] = {}
        # 같은 열차가 두 행(도착·출발 등)으로 오면 가장 최근에 만든 행 하나만 둔다.
        latest: dict[tuple[str, str, str], tuple[str, list[Train], int]] = {}
        for name, lines, items in answers:
            for item in items:
                line = SUBWAY_ID_TO_LINE.get(str(item.get("subwayId")))
                if line is None:
                    logger.warning("모르는 subwayId라 뺐어요: %s", item.get("subwayId"))
                    continue
                if own_lines is not None and line not in own_lines:
                    continue
                if lines is not None and line not in lines:
                    continue  # 노선 전용 이름으로 받을 호선은 그 이름의 응답에서만 받는다
                statn = item.get("statnNm")
                if statn and statn != name:
                    continue  # 조회한 역이 아닌 역의 행(인천 예술회관에서 김포공항·신창 열차)
                destination, towards = parse_train_line_nm(item.get("trainLineNm"))
                dest = readable(destination) or readable(item.get("bstatnNm"))
                if dest in BRANCH_SKIP.get((station.id, line), frozenset()):
                    continue  # 이 역을 지나지 않는 본선 열차(관리자 안내)
                direction = arrival_direction(item)
                if self._ends_before(station, line, direction, dest, item):
                    continue  # 이 역에 오기 전에 끝나거나 갈라지는 열차(성수의 외선 삼성행 막차)
                if (
                    dest
                    and self._index.same_station(dest, station.id)
                    and not self._keeps_running(station, line, direction, towards, item, now)
                ):
                    continue  # 이 역에서 끝나는 열차는 탈 수 없다(서울역 공항철도 "서울행")
                towards = self._heading(station, line, direction, towards)
                key = (line, direction, towards)
                trains = grouped.setdefault(key, [])
                message = str(item.get("arvlMsg2") or "")
                if is_departed(message):
                    continue  # 이미 이 역을 떠난 열차(스펙 6.7 규칙 5)
                if is_stale(item, now):
                    continue  # 너무 오래전에 만든 정보: 이미 지나간 열차일 수 있다
                train = Train(
                    destination=dest,
                    remaining_sec=compute_remaining_sec(item, now),
                    message=message,
                    is_last=is_last(item),
                    is_express=is_express(item),
                    train_no=str(item.get("btrainNo") or "") or None,
                    current_station=readable(item.get("arvlMsg3")),
                    exact=has_exact_seconds(item),
                )
                made = str(item.get("recptnDt") or "")
                if train.train_no:
                    seen_key = (key[0], key[1], train.train_no)
                    seen = latest.get(seen_key)
                    if seen is not None:
                        if seen[0] < made:  # 더 최근 행으로 바꾼다
                            seen[1][seen[2]] = train
                            latest[seen_key] = (made, seen[1], seen[2])
                        continue
                    latest[seen_key] = (made, trains, len(trains))
                trains.append(train)
        result = []
        for (line, direction, towards), trains in grouped.items():
            trains.sort(key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0))
            if trains:
                result.append(
                    ArrivalGroup(
                        line=line,
                        direction=direction,
                        towards=towards,
                        trains=trains[:limit] if limit is not None else trains,
                    )
                )
        return result

    def _ends_before(
        self, station: Station, line: str, direction: str, dest: str | None, item: dict
    ) -> bool:
        """행선지가 이 역보다 먼저 나오거나 그 앞에서 갈라져, 여기 오지 않는 열차인지.

        실시간은 이미 행선지에 닿은 열차도 그 너머 역에 준다(구로에 선 구로행이 의정부에).
        갈라지기 전의 지선 열차도 본선 역에 준다(금천구청에서 갈라지는 광명행이 석수에).
        역이나 지나는 길을 모르면 오는 열차로 본다.
        """
        trips = self._measured.current_trips() if self._measured is not None else None
        end = self._index.resolve(dest, line) if dest else None
        current = readable(item.get("arvlMsg3"))
        here = self._index.resolve(current, line) if current else None
        if trips is None or end is None or here is None or station.id in (end.id, here.id):
            return False
        if goes_via(trips, line, direction, end.id, station.id, end.id):
            return False  # 행선지를 지나 한 바퀴 도는 열차(2호선 성수행)
        if here.id == end.id or goes_via(trips, line, direction, here.id, end.id, station.id):
            return True
        # 행선지로 가는 길과 이 역으로 오는 길을 둘 다 아는데, 그 행선지 열차는 여기를 안 지난다.
        return (
            goes_via(trips, line, direction, here.id, end.id, end.id)
            and goes_via(trips, line, direction, here.id, station.id, station.id)
            and not goes_via(trips, line, direction, here.id, station.id, end.id)
        )

    def _keeps_running(
        self,
        station: Station,
        line: str,
        direction: str,
        towards: str | None,
        item: dict,
        now: datetime,
    ) -> bool:
        """행선지가 이 역이지만 번호만 바꾸고 계속 달리는 열차인지(2호선 본선, 성수).

        다른 역(구로·사당·죽전)에서는 정말 끝나는 열차도 그 너머의 방면을 달고 오므로 성수만 본다.
        """
        if (station.id, line) != (RENUMBER_STATION, RENUMBER_LINE):
            return False
        if not towards or self._index.same_station(towards, station.id):
            return False
        trips = self._measured.current_trips() if self._measured is not None else None
        if trips is None:
            return True
        arrives = now + timedelta(seconds=compute_remaining_sec(item, now) or 0)
        train_no = str(item.get("btrainNo") or "")
        number = train_no[-3:]
        nearby: list[bool] = []  # 날마다: 예상 도착 무렵에 떠나는 본선이 있는지
        same_run: list[tuple[float, bool]] = []  # (예상 도착과의 차이, 바로 뒤에 떠나는 본선)
        for service_day, tag in service_days(arrives):
            starts, ends = self._loop_runs(trips.day(tag), station, line, direction)
            if not starts:
                continue
            midnight = datetime.combine(service_day, time(0), tzinfo=KST)
            secs = (arrives - midnight).total_seconds()
            nearby.append(any(abs(dep - secs) <= LOOP_DEPARTS_WITHIN_SEC for dep in starts))
            end = ends.get(number)
            if end is not None and abs(end - secs) <= LOOP_SAME_RUN_SEC:
                followed = not train_no.startswith(LOOP_ENDS_PREFIX) and any(
                    0 <= dep - end <= LOOP_FOLLOWED_WITHIN_SEC for dep in starts
                )
                same_run.append((abs(end - secs), followed))
        if same_run:
            return min(same_run)[1]
        return any(nearby) or not nearby  # 그날의 운행을 모르면 대부분인 계속 달리는 열차로 본다

    @staticmethod
    def _loop_runs(
        day: DayTrips, station: Station, line: str, direction: str
    ) -> tuple[list[int], dict[str, int]]:
        """본선 운행이 이 역에서 떠나는 시각들과, 이 역에 끝나는 운행의 번호 뒤 세 자리 → 도착.

        실시간 번호는 첫 자리만 운행표(2)와 다르다. 2026-11-16 월요일 실제 열차에서 뒤 세 자리는
        모두 운행표에 있었고 도착 시각의 차이는 20분이 안 되었다.
        """
        starts: list[int] = []
        ends: dict[str, int] = {}
        stop = day.stop_index(station.id)
        if stop is None:
            return starts, ends
        for p, pos in day.patterns_at(stop):
            pattern = day.patterns[p]
            if (pattern.line, pattern.direction) != (line, direction):
                continue
            for trip in range(pattern.n_trips):
                no = pattern.trip_meta(trip).train_no or ""
                if not no.startswith(RENUMBER_SERIES):
                    continue
                if pos == 0:
                    starts.append(pattern.dep(trip, 0))
                elif pos == len(pattern.stops) - 1:
                    ends[no[-3:]] = pattern.arr(trip, pos)
        return starts, ends

    def _heading(
        self, station: Station, line: str, direction: str, towards: str | None
    ) -> str | None:
        """묶음의 방면. 실시간 방면이 실제 다음 역과 다르게 오는 곳을 바로잡는다."""
        fixed = NEXT_STATION_FIXES.get((station.id, line, direction))
        if fixed is not None:  # 6호선 응암 순환
            found = self._index.get(fixed)
            return found.name if found else towards
        target = self._index.resolve_towards(towards, line) if towards else None
        if target is None:
            return towards
        if target.id == station.id:
            # 예전 종착역(인천공항1터미널·종합운동장)은 연장 구간 쪽 열차의 방면이 이 역
            # 자신으로 온다. 그 방향의 다음 역으로 바꾼다(모르면 그대로 둔다).
            next_id = self._index.neighbor(station.id, line, direction)
            found = self._index.get(next_id) if next_id else None
            return found.name if found else towards
        if self._index.resolve(towards, line) is None:
            return target.name  # 실시간 조회 이름으로만 오는 방면(응암순환(상선) → 응암)
        return towards

    async def _apply_positions(
        self, groups: list[ArrivalGroup], station: Station
    ) -> list[ArrivalGroup]:
        """켠 노선에서 초 단위 값이 없는 열차의 남은 시간을 열차 위치로 계산한다.

        위치를 못 받거나 계산하지 못하면 그 열차는 그대로(문구 어림, realtime)다.
        """
        if self._positions is None or self._measured is None:
            return groups
        lines = {
            g.line
            for g in groups
            if g.line in self._now_lines and any(not t.exact and t.train_no for t in g.trains)
        }
        data, trips = self._measured.current(), self._measured.current_trips()
        if not lines or data is None or trips is None:
            return groups
        now = kst_from_epoch(self._clock())
        out = []
        for group in groups:
            if group.line not in lines:
                out.append(group)
                continue
            by_no = {_bare_no(p.train_no): p for p in await self._positions.positions(group.line)}
            trains = []
            for train in group.trains:
                pos = None if train.exact else by_no.get(_bare_no(train.train_no))
                if (
                    pos is not None
                    and (now - (pos.stamped_at or pos.seen_at)).total_seconds()
                    > NOW_POSITION_MAX_AGE_SEC
                ):
                    pos = None  # 오래된 위치는 "곧 도착"을 너무 이르게 보일 수 있다
                eta = (
                    estimate_arrival(pos, station.id, trips=trips, measured=data, now=now)
                    if pos is not None
                    else None
                )
                if eta is not None:
                    remaining = int((eta - now).total_seconds())
                    train = train.model_copy(
                        update={"remaining_sec": remaining, "basis": "position"}
                    )
                trains.append(train)
            trains.sort(key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0))
            out.append(group.model_copy(update={"trains": trains}))
        return out

    async def _reach(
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
        if enough or self._timetable is None or group.direction is None:
            return group.model_copy(update={"trains": head or group.trains[:TRAINS_PER_GROUP]})
        after = now + timedelta(seconds=near[-1] + AT_SAME_TRAIN_SEC if near else 0)
        on_branch = self._is_branch_start(group, station)
        try:
            found = await asyncio.wait_for(
                self._departures(
                    station, group.line, group.direction, on_branch, after, BRANCH_LOOKAHEAD
                ),
                FILL_BUDGET_SEC,
            )
        except (UpstreamFailure, TimeoutError) as e:
            logger.warning("통학 알림 시간표 실패 %s: %s", station.id, type(e).__name__)
            return group.model_copy(update={"trains": group.trains})
        known = [
            (now + timedelta(seconds=t.remaining_sec), t)
            for t in live
            if t.remaining_sec is not None
        ]
        added = [
            timetable_train(t, now, "measured" if t.source == "measured" else "timetable")
            for t in self._not_live(self._towards_only(found, group, station, towards), known)
        ]
        trains = sorted(
            [*live, *added], key=lambda t: (t.remaining_sec is None, t.remaining_sec or 0)
        )
        caught = [i for i, t in enumerate(trains) if (t.remaining_sec or 0) >= reach_sec]
        return group.model_copy(update={"trains": trains[: caught[0] + 1] if caught else trains})

    def _not_live(
        self, found: list[TimetableTrain], live: list[tuple[datetime, Train]]
    ) -> list[TimetableTrain]:
        """시간표 열차 가운데 실시간·위치로 이미 아는 열차(예상 도착, 열차)를 뺀 것."""
        out = []
        for i, t in enumerate(found):
            around = [x.departs_at for x in found[max(i - 1, 0) : i + 2]]
            gaps = [(b - a).total_seconds() for a, b in zip(around, around[1:], strict=False)]
            # 앞뒤 열차를 몰라 배차를 알 수 없으면 넓히지 않는다(막차를 지우지 않게)
            wide = min(min(gaps) * SAME_TRAIN_HEADWAY_SHARE, SAME_TRAIN_MAX_SEC) if gaps else 0
            if not any(self._is_same_train(t, when, train, wide) for when, train in live):
                out.append(t)
        return out

    def _is_same_train(
        self, planned: TimetableTrain, when: datetime, train: Train, wide_sec: float
    ) -> bool:
        late = (planned.departs_at - when).total_seconds()
        if abs(late) <= AT_SAME_TRAIN_SEC:
            return True
        number = _bare_no(planned.train_no)
        if number and number == _bare_no(train.train_no):
            return abs(late) <= SAME_NUMBER_SEC
        return (
            0 < late <= wide_sec
            and planned.is_express == train.is_express
            and bool(planned.destination and train.destination)
            and self._index.same_station(planned.destination, train.destination)
        )

    def _towards_only(
        self,
        found: list[TimetableTrain],
        group: ArrivalGroup,
        station: Station,
        towards: str | None,
    ) -> list[TimetableTrain]:
        """시간표 열차 가운데 `towards`를 지나는 것(강동의 마천행·하남검단산행).

        운행표가 없거나 맞는 열차를 하나도 못 찾으면 거르지 않는다.
        """
        trips = self._measured.current_trips() if self._measured is not None else None
        target = self._index.resolve(towards, group.line) if towards else None
        if trips is None or target is None:
            return found
        return [
            t for t in found if self._goes_past(trips, station, group, target.id, t.destination)
        ] or found

    def _with_neighbors(self, group: ArrivalGroup, station: Station) -> ArrivalGroup:
        """열차가 오는 쪽 역(`StationIndex.previous`)과 가는 쪽 역을 붙인다. 모르면 비워 둔다."""
        if group.direction is None or group.direction not in directions(group.line):
            return group

        def name(station_id: str | None) -> str | None:
            found = self._index.get(station_id) if station_id else None
            # 세 역을 한 줄에 놓으므로 괄호 속 부기명(충정로(경기대입구))은 뺀다
            return re.sub(r"\(.*\)$", "", found.name) if found else station_id

        if self._is_branch_start(group, station):
            branch = BRANCH_STARTS[(station.id, group.line)]
            return group.model_copy(update={"prev_station": None, "next_station": name(branch)})
        return group.model_copy(
            update={
                "prev_station": name(self._index.previous(station.id, group.line, group.direction)),
                "next_station": name(self._index.neighbor(station.id, group.line, group.direction)),
            }
        )

    def _is_branch_start(self, group: ArrivalGroup, station: Station) -> bool:
        """이 역에서 출발하는 지선 열차의 묶음인지(방면이 지선의 첫 역)."""
        branch = BRANCH_STARTS.get((station.id, group.line))
        return bool(branch and group.towards and self._index.same_station(group.towards, branch))

    @staticmethod
    def _splits(station: Station, line: str, direction: str) -> bool:
        """이 방향에 본선 열차와 이 역에서 출발하는 지선 열차가 섞이는지."""
        return BRANCH_TRAINS.get((station.id, line), ("",))[0] == direction

    def _on_branch(
        self, station: Station, line: str, direction: str, destination: str | None
    ) -> bool:
        """이 역에서 출발하는 지선 열차인지 행선지로 본다."""
        if not destination or not self._splits(station, line, direction):
            return False
        return self._index.same_station(destination, BRANCH_TRAINS[(station.id, line)][1])

    async def _departures(
        self,
        station: Station,
        line: str,
        direction: str,
        on_branch: bool,
        after: datetime,
        count: int,
    ) -> list[TimetableTrain]:
        """시간표에서 `count`대. 본선과 지선이 섞이는 방향이면 한쪽만 고른다."""
        if not self._splits(station, line, direction):
            return await self._timetable.trains(station.id, line, direction, after, count)
        found = await self._timetable.trains(station.id, line, direction, after, BRANCH_LOOKAHEAD)
        return [
            t
            for t in found
            if self._on_branch(station, line, direction, t.destination) == on_branch
        ][:count]

    def _heads_towards(
        self, group: ArrivalGroup, station: Station, towards: str, line: str | None
    ) -> bool:
        """실시간 그룹은 방면 이름으로, 시간표 그룹(방면 없음)은 그 방면 쪽 방향으로 맞춘다."""
        if group.towards:
            return self._index.same_station(group.towards, towards, group.line)
        if group.source != "timetable":
            return False
        target = self._index.resolve(towards, line or group.line)
        if target is None:
            return False
        return group.direction == self._index.direction(station.id, group.line, target.id)

    def _passing(
        self, groups: list[ArrivalGroup], station: Station, towards: str
    ) -> list[ArrivalGroup]:
        """`towards` 역을 지나는 열차만 남긴 묶음들.

        급행으로 시작하는 경로의 방면은 옆 역이 아닌 다음 정차역이라 묶음 이름으로 찾을 수 없다.
        그래서 열차마다 행선지까지 가는 길에 그 역이 있는지 운행표로 본다. 옆 역 방면과 같이
        그 역에 서지 않는 열차도 함께 보인다.
        """
        trips = self._measured.current_trips() if self._measured is not None else None
        if trips is None:
            return []
        out = []
        for group in groups:
            target = self._index.resolve(towards, group.line)
            if target is None:
                continue
            trains = [
                t
                for t in group.trains
                if self._goes_past(trips, station, group, target.id, t.destination)
            ]
            if trains:
                out.append(group.model_copy(update={"trains": trains}))
        return out

    def _goes_past(
        self,
        trips: TripsData,
        station: Station,
        group: ArrivalGroup,
        via_id: str,
        destination: str | None,
    ) -> bool:
        """그 묶음의 `destination`행 열차가 `via_id`를 지나는지. 행선지를 모르면 아니라고 본다."""
        dest = self._index.resolve(destination, group.line) if destination else None
        if dest is None or group.direction is None:
            return False
        ends = (dest.id, ENDS_OUTSIDE_TRIPS.get((group.line, group.direction, dest.id)))
        return any(
            end and goes_via(trips, group.line, group.direction, station.id, via_id, end)
            for end in ends
        )

    async def _fill_missing(
        self, groups: list[ArrivalGroup], station: Station, only_line: str | None = None
    ) -> list[ArrivalGroup]:
        """실시간 그룹이 없는 방향은 시간표로, 비서울 노선은 빈 "none" 그룹으로 채운다.

        지선이 갈라지는 역(성수·신도림)은 그 방향의 본선과 지선을 따로 보고 따로 채운다.

        시간표는 방향마다 동시에 묻고, 모두 합쳐 FILL_BUDGET_SEC 안에 끝나지 않으면 건너뛴다
        (서울시 API가 느려도 도착 응답이 늦어지지 않게).
        """
        have = {(g.line, g.direction, self._is_branch_start(g, station)) for g in groups}
        now = kst_from_epoch(self._clock())
        lines = [x for x in station.lines if only_line is None or x == only_line]
        extra = [
            ArrivalGroup(line=x, direction=None, towards=None, trains=[], source="none")
            for x in lines
            if not StationIndex.realtime_supported(x)
        ]
        if self._timetable is None:
            return extra
        wanted = [
            (x, d, on_branch)
            for x in lines
            if StationIndex.realtime_supported(x)
            for d in directions(x)
            for on_branch in ((False, True) if self._splits(station, x, d) else (False,))
            if (x, d, on_branch) not in have
        ]
        if not wanted:
            return extra
        calls = [
            self._departures(station, x, d, on_branch, now, TRAINS_PER_GROUP)
            for x, d, on_branch in wanted
        ]
        try:
            results = await asyncio.wait_for(
                asyncio.gather(*calls, return_exceptions=True), FILL_BUDGET_SEC
            )
        except TimeoutError:
            logger.warning(
                "시간표 대체가 %s초 안에 끝나지 않아 건너뛰었어요: %s", FILL_BUDGET_SEC, station.id
            )
            return extra
        for (x, d, on_branch), found in zip(wanted, results, strict=True):
            if isinstance(found, UpstreamFailure):
                logger.warning("시간표 대체 실패 %s %s: %s", x, d, found.reason)
                continue
            if isinstance(found, BaseException):
                raise found
            if found:
                extra.append(
                    ArrivalGroup(
                        line=x,
                        direction=d,
                        towards=BRANCH_STARTS[(station.id, x)] if on_branch else None,
                        trains=[
                            timetable_train(
                                t, now, "measured" if found[0].source == "measured" else "timetable"
                            )
                            for t in found
                        ],
                        source="measured" if found[0].source == "measured" else "timetable",
                    )
                )
        return extra
