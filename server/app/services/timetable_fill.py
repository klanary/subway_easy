"""실시간에 없는 열차를 시간표에서 찾고, 실시간으로 이미 아는 열차는 뺀다."""

import asyncio
import logging
from datetime import datetime

from app.core.errors import UpstreamFailure
from app.models.schemas import ArrivalGroup, TimetableTrain, Train
from app.services.branches import BRANCH_STARTS, Branches
from app.services.normalize import bare_no
from app.services.station_index import Station, StationIndex
from app.services.timetable_service import TimetableService

logger = logging.getLogger("app.arrivals")

TRAINS_PER_GROUP = 2
# 시간표 열차가 실시간·위치 열차와 이만큼 안이면 같은 열차로 보고 뺀다.
# 그 사이의 시간표 열차는 남긴다(최종 리뷰).
AT_SAME_TRAIN_SEC = 90
# 배차가 길면 시간표가 실시간보다 이만큼 늦어도 같은 열차일 수 있다(2026-12-23 정자, 107초).
# 배차의 1/3까지만 넓혀, 바로 뒤따르는 다른 열차를 지우지 않는다.
SAME_TRAIN_MAX_SEC = 180
SAME_TRAIN_HEADWAY_SHARE = 1 / 3
SAME_NUMBER_SEC = 600  # 번호가 같으면 이만큼 늦거나 일러도 같은 열차다
BRANCH_LOOKAHEAD = 40  # 본선과 지선이 섞인 시간표에서 이만큼 받아 가른다(지선은 10~20분 간격)
FILL_BUDGET_SEC = 3.0  # 시간표 대체 전체에 쓰는 시간 상한


def directions(line: str) -> tuple[str, str]:
    """2호선은 내선·외선, 그 밖은 상행·하행(서울시 실시간 updnLine 표기)."""
    return ("내선", "외선") if line == "2호선" else ("상행", "하행")


def timetable_train(t: TimetableTrain, now: datetime) -> Train:
    return Train(
        basis="measured" if t.source == "measured" else "timetable",
        destination=t.destination,
        remaining_sec=max(0, int((t.departs_at - now).total_seconds())),
        message=f"{t.departs_at:%H:%M} 출발",
        is_last=False,
        is_express=t.is_express,
        train_no=t.train_no,
    )


class TimetableFill:
    def __init__(self, index: StationIndex, timetable: TimetableService, branches: Branches):
        self._index = index
        self._timetable = timetable
        self._branches = branches

    async def departures(
        self,
        station: Station,
        line: str,
        direction: str,
        on_branch: bool,
        after: datetime,
        count: int,
    ) -> list[TimetableTrain]:
        """시간표에서 `count`대. 본선과 지선이 섞이는 방향이면 한쪽만 고른다."""
        if not self._branches.splits(station, line, direction):
            return await self._timetable.trains(station.id, line, direction, after, count)
        found = await self._timetable.trains(station.id, line, direction, after, BRANCH_LOOKAHEAD)
        return [
            t
            for t in found
            if self._branches.on_branch(station, line, direction, t.destination) == on_branch
        ][:count]

    async def missing(
        self,
        groups: list[ArrivalGroup],
        station: Station,
        only_line: str | None,
        now: datetime,
    ) -> list[ArrivalGroup]:
        """실시간 그룹이 없는 방향은 시간표로, 비서울 노선은 빈 "none" 그룹으로 채운다.

        지선이 갈라지는 역(성수·신도림)은 그 방향의 본선과 지선을 따로 보고 따로 채운다.

        시간표는 방향마다 동시에 묻고, 모두 합쳐 FILL_BUDGET_SEC 안에 끝나지 않으면 건너뛴다
        (서울시 API가 느려도 도착 응답이 늦어지지 않게).
        """
        have = {(g.line, g.direction, self._branches.starts_here(g, station)) for g in groups}
        lines = [x for x in station.lines if only_line is None or x == only_line]
        extra = [
            ArrivalGroup(line=x, direction=None, towards=None, trains=[], source="none")
            for x in lines
            if not StationIndex.realtime_supported(x)
        ]
        wanted = [
            (x, d, on_branch)
            for x in lines
            if StationIndex.realtime_supported(x)
            for d in directions(x)
            for on_branch in self._branches.parts(station, x, d)
            if (x, d, on_branch) not in have
        ]
        if not wanted:
            return extra
        calls = [
            self.departures(station, x, d, on_branch, now, TRAINS_PER_GROUP)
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
            trains = [timetable_train(t, now) for t in found]
            if trains:
                extra.append(
                    ArrivalGroup(
                        line=x,
                        direction=d,
                        towards=BRANCH_STARTS[(station.id, x)] if on_branch else None,
                        trains=trains,
                        source=trains[0].basis,
                    )
                )
        return extra

    def not_live(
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
        number = bare_no(planned.train_no)
        if number and number == bare_no(train.train_no):
            return abs(late) <= SAME_NUMBER_SEC
        return (
            0 < late <= wide_sec
            and planned.is_express == train.is_express
            and bool(planned.destination and train.destination)
            and self._index.same_station(planned.destination, train.destination)
        )
