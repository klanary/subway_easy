"""역·호선·방향의 시간표 열차. 모든 노선을 VM이 만든 운행표에서 찾는다.

1~9호선은 서울시 공식 시간표로, 그 밖은 실측으로 만든 운행이다. 경로 검색도 같은 운행표를 쓴다.
"""

from datetime import datetime

from app.core.errors import InvalidRequest, NotFound
from app.models.schemas import TimetableTrain
from app.services.measured_store import MeasuredStore
from app.services.normalize import normalize_line
from app.services.station_index import StationIndex
from app.services.timetable import OFFICIAL_LINES

DIRECTIONS = frozenset({"상행", "하행", "내선", "외선"})


class TimetableService:
    def __init__(self, index: StationIndex, measured: MeasuredStore):
        self._index = index
        self._measured = measured

    def trains(
        self, station_id: str, line: str, direction: str, after: datetime, count: int
    ) -> list[TimetableTrain]:
        """`after` 이후 열차 `count`대. 비서울 노선이거나 운행표가 없으면 빈 목록."""
        station = self._index.get(station_id)
        if station is None:
            raise NotFound()
        if direction not in DIRECTIONS:
            raise InvalidRequest("PARAMS")
        line = normalize_line(line)
        if not StationIndex.realtime_supported(line):
            return []
        # 수집이 오래 멈췄으면(`as_of`) 실측 노선의 옛 시각을 내지 않는다.
        if line not in OFFICIAL_LINES and self._measured.current() is None:
            return []
        trips = self._measured.current_trips()
        if trips is None:
            return []
        return trips.departures(
            station.id,
            line,
            direction,
            after,
            count,
            ends_here=lambda dest: self._index.same_station(dest, station.id),
        )
