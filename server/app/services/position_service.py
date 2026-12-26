"""실시간 열차 위치를 노선별로 받아 우리 역 id로 바꾼다(설계 2026-11-22 열차 위치 도착 계산).

- 노선별 20초 캐시(도착 API와 같은 값).
- 받기 실패·빈 응답은 빈 목록이다. 위치가 없으면 부르는 쪽은 지금처럼(도착 API·시간표) 답한다.
- 신분당선 등은 열차가 같은 상태로 있어도 `recptnDt`가 계속 새로 찍힌다. 그래서 그 상태를 처음
  본 때를 기억해 쓴다. 그러지 않으면 도착 예상이 시간이 가는 만큼 뒤로 밀린다(2026-12-24 판교).
- 위치의 `statnTnm`은 종착역이다(도착 API와 뜻이 다르다).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.cache.ttl_cache import TtlCache
from app.clients.seoul_position import SeoulPositionClient
from app.core.clock import kst_from_epoch, kst_from_seoul
from app.core.errors import UpstreamFailure
from app.services.measured import direction_name
from app.services.remaining_time import is_last
from app.services.station_index import StationIndex

logger = logging.getLogger("app.positions")

POSITIONS_TTL_SEC = 20
STALE_SEC = 600  # 이보다 오래전에 만든 위치는 쓰지 않는다
WATCH_SEC = 25  # 지켜보는 노선을 다시 받는 간격(캐시 20초보다 길게)
_NIGHT_HOURS = range(1, 5)  # 열차가 없는 시간에는 지켜보지 않는다
MEMORY_GAP_SEC = 120  # 이만큼 안 보다가 다시 본 열차는 처음 보는 것으로 친다
# 이보다 오래 같은 상태면 서 있는 열차라 처음 본 때를 쓰지 않는다. 신분당선 청계산입구 ↔ 판교는
# 달리는 데만 330초까지 걸린다
HELD_SEC = 420
# 도착·출발 상태의 시각이 늘 새로 찍히는 노선: 처음 볼 때 이미 지나 있던 시간의 중앙값
# (2026-12-23 08~11시 원본 응답, 도착 31초·출발 28초)
FIRST_SIGHT_AGE_SEC: dict[str, int] = {"신분당선": 30}
_STATUSES = frozenset({0, 1, 2, 3})  # 진입, 도착, 출발, 전역출발


@dataclass(frozen=True)
class TrainPosition:
    line: str
    direction: str  # 상행·하행·내선·외선
    train_no: str
    station_id: str  # 지금 있는(다가가는) 우리 역 id
    status: int  # 0 진입, 1 도착, 2 출발, 3 전역출발
    seen_at: datetime  # 지금 상태가 된 때(같은 상태로 이어서 보이면 처음 본 때)
    dest_name: str | None  # 종착역
    express: bool  # directAt이 0이 아니면(급행·특급·ITX)
    # 위치가 마지막으로 찍힌 때. 위치가 오래됐는지는 이것으로 본다
    stamped_at: datetime | None = field(default=None, compare=False)
    last: bool = False  # 막차(lstcarAt)


@dataclass(frozen=True)
class _Sight:
    """한 열차를 마지막으로 본 역·상태와, 그 상태를 처음 본 때."""

    station_id: str
    status: int
    since: datetime
    looked_at: datetime


def _destination(row: dict) -> str | None:
    """종착역 이름. 2호선은 "성수종착", "신도림지선"처럼 말을 붙여 적는다."""
    name = str(row.get("statnTnm") or "")
    return name.removesuffix("종착").removesuffix("지선") or None


class PositionService:
    def __init__(
        self,
        client: SeoulPositionClient,
        index: StationIndex,
        cache: TtlCache[list[dict]],
        clock: Callable[[], float],
    ):
        self._client = client
        self._index = index
        self._cache = cache
        self._clock = clock
        self._sights: dict[tuple[str, int, str], _Sight] = {}  # (호선, 방향, 열차 번호)

    async def positions(self, line: str) -> list[TrainPosition]:
        try:
            cached = await self._cache.get_or_fetch(
                line, lambda: self._client.fetch_positions(line)
            )
        except UpstreamFailure as e:
            logger.warning("위치 받기 실패 %s: %s", line, type(e).__name__)
            return []
        now = kst_from_epoch(self._clock())
        self._sights = {
            key: sight
            for key, sight in self._sights.items()
            if (now - sight.looked_at).total_seconds() <= MEMORY_GAP_SEC
        }
        out = []
        for row in cached.value:
            position = self._parse(row, line, now)
            if position is not None:
                out.append(position)
        return out

    async def watch(
        self,
        lines: Sequence[str],
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """서버가 떠 있는 동안 `lines`의 위치를 이어서 받아, 상태가 바뀐 때를 기억해 둔다.

        이렇게 해야 처음 묻는 사람에게도 열차가 앞 역을 떠난 때부터 센 도착을 보일 수 있다.
        """
        while True:
            if kst_from_epoch(self._clock()).hour not in _NIGHT_HOURS:
                for line in lines:
                    try:
                        await self.positions(line)
                    except Exception:  # 한 번의 뜻밖의 오류로 지켜보기가 조용히 멈추지 않게 한다
                        logger.exception("위치 지켜보기 실패 %s", line)
            await sleep(WATCH_SEC)

    def _parse(self, row: dict, line: str, now: datetime) -> TrainPosition | None:
        try:
            status = int(str(row.get("trainSttus")))
            code = int(str(row.get("updnLine")))
            seen = kst_from_seoul(row.get("recptnDt"))
        except ValueError:
            return None
        train_no = str(row.get("trainNo") or "")
        if status not in _STATUSES or code not in (0, 1) or not train_no:
            return None
        seen = min(seen, now)  # 미래 시각이면 지금으로
        if (now - seen).total_seconds() > STALE_SEC:
            return None
        station = self._index.resolve(str(row.get("statnNm") or ""), line)
        if station is None:
            return None
        since = self._since((line, code, train_no), station.id, status, seen, now)
        return TrainPosition(
            line=line,
            direction=direction_name(line, code),
            train_no=train_no,
            station_id=station.id,
            status=status,
            seen_at=since,
            dest_name=_destination(row),
            express=str(row.get("directAt") or "0") != "0",
            stamped_at=seen,
            last=is_last(row),
        )

    def _since(
        self,
        key: tuple[str, int, str],
        station_id: str,
        status: int,
        seen: datetime,
        now: datetime,
    ) -> datetime:
        """이 열차가 지금 상태가 된 때. 이어서 보던 열차면 그 상태를 처음 본 때다."""
        last = self._sights.get(key)
        if last is not None and (last.station_id, last.status) == (station_id, status):
            since = min(last.since, seen)
        else:
            since = seen
            if last is None and status in (1, 2):
                since -= timedelta(seconds=FIRST_SIGHT_AGE_SEC.get(key[0], 0))
        self._sights[key] = _Sight(station_id, status, since, now)
        return seen if (seen - since).total_seconds() > HELD_SEC else since
