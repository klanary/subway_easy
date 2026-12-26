"""서울시 실시간 도착 줄에서 이 역에서 탈 수 있는 열차만 골라 호선·방향·방면으로 묶는다."""

import logging
import re
from datetime import datetime, time, timedelta

from app.core.clock import KST
from app.models.schemas import ArrivalGroup, Train
from app.services.measured_store import MeasuredStore
from app.services.normalize import SUBWAY_ID_TO_LINE, arrival_direction
from app.services.raptor import RENUMBER_LINE, RENUMBER_SERIES, RENUMBER_STATION
from app.services.remaining_time import (
    compute_remaining_sec,
    has_exact_seconds,
    is_departed,
    is_express,
    is_last,
    is_stale,
    made_at,
    parse_train_line_nm,
)
from app.services.station_index import NEXT_STATION_FIXES, Station, StationIndex
from app.services.stop_order import goes_via
from app.services.timetable import service_days
from app.services.trips import DayTrips

logger = logging.getLogger("app.arrivals")

# (역, 호선) → 그 역을 지나지 않는 행선지. 서울시 관리자 안내: 경의중앙선 서울역·신촌 지선에
# 덕소·팔당·용문·지평·청량리·용산행 본선 열차가 섞여 온다(2026-11-22 실제 응답으로도 확인).
_GYEONGUI_MAINLINE = frozenset({"덕소", "팔당", "용문", "지평", "청량리", "용산"})
BRANCH_SKIP: dict[tuple[str, str], frozenset[str]] = {
    ("서울", "경의중앙선"): _GYEONGUI_MAINLINE,
    ("신촌", "경의중앙선"): _GYEONGUI_MAINLINE,
}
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


def readable(name: str | None) -> str | None:
    """글자(한글·영문)가 없는 행선지("-2" 등, 2026-11-13 밤 실제 응답)는 모르는 것으로 본다."""
    if name and re.search(r"[가-힣A-Za-z]", name):
        return name
    return None


class ArrivalRows:
    def __init__(self, index: StationIndex, measured: MeasuredStore):
        self._index = index
        self._measured = measured

    def groups(
        self,
        answers: list[tuple[str, frozenset[str] | None, list[dict]]],
        station: Station,
        now: datetime,
    ) -> list[ArrivalGroup]:
        """answers는 (조회 이름, 그 이름으로만 받을 호선, 줄)이다. 묶음마다 이른 열차부터 준다."""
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
                exact = has_exact_seconds(item)
                train = Train(
                    destination=dest,
                    remaining_sec=compute_remaining_sec(item, now),
                    message=message,
                    is_last=is_last(item),
                    is_express=is_express(item),
                    train_no=str(item.get("btrainNo") or "") or None,
                    current_station=readable(item.get("arvlMsg3")),
                    basis="realtime" if exact else "position",
                    exact=exact,
                    made_at=made_at(item),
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
                    ArrivalGroup(line=line, direction=direction, towards=towards, trains=trains)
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
        trips = self._measured.current_trips()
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
        trips = self._measured.current_trips()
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
