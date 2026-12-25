"""고른 방면으로 가는 열차를 찾는다: 묶음의 방면 이름으로, 안 되면 운행표의 길로."""

from app.models.schemas import ArrivalGroup, TimetableTrain
from app.services.measured_store import MeasuredStore
from app.services.station_index import Station, StationIndex
from app.services.stop_order import goes_via
from app.services.trips import TripsData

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


class Towards:
    def __init__(self, index: StationIndex, measured: MeasuredStore):
        self._index = index
        self._measured = measured

    def matches(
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

    def passing(
        self, groups: list[ArrivalGroup], station: Station, towards: str
    ) -> list[ArrivalGroup]:
        """`towards` 역을 지나는 열차만 남긴 묶음들.

        급행으로 시작하는 경로의 방면은 옆 역이 아닌 다음 정차역이라 묶음 이름으로 찾을 수 없다.
        그래서 열차마다 행선지까지 가는 길에 그 역이 있는지 운행표로 본다. 옆 역 방면과 같이
        그 역에 서지 않는 열차도 함께 보인다.
        """
        trips = self._measured.current_trips()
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
                if self._goes_past(
                    trips, station, group.line, group.direction, target.id, t.destination
                )
            ]
            if trains:
                out.append(group.model_copy(update={"trains": trains}))
        return out

    def only(
        self,
        found: list[TimetableTrain],
        group: ArrivalGroup,
        station: Station,
        towards: str | None,
    ) -> list[TimetableTrain]:
        """시간표 열차 가운데 `towards`를 지나는 것(강동의 마천행·하남검단산행).

        운행표가 없거나 맞는 열차를 하나도 못 찾으면 거르지 않는다.
        """
        trips = self._measured.current_trips()
        target = self._index.resolve(towards, group.line) if towards else None
        if trips is None or target is None:
            return found
        return [
            t
            for t in found
            if self._goes_past(
                trips, station, group.line, group.direction, target.id, t.destination
            )
        ] or found

    def passes(
        self, station: Station, line: str, direction: str, destination: str, via: str
    ) -> bool:
        """이 역에서 탄 `destination`행 열차가 `via` 역을 지나는지. 모르면 아니라고 본다."""
        trips = self._measured.current_trips()
        target = self._index.resolve(via, line)
        if trips is None or target is None:
            return False
        return self._goes_past(trips, station, line, direction, target.id, destination)

    def _goes_past(
        self,
        trips: TripsData,
        station: Station,
        line: str,
        direction: str | None,
        via_id: str,
        destination: str | None,
    ) -> bool:
        """그 방향의 `destination`행 열차가 `via_id`를 지나는지. 행선지를 모르면 아니라고 본다."""
        dest = self._index.resolve(destination, line) if destination else None
        if dest is None or direction is None:
            return False
        ends = (dest.id, ENDS_OUTSIDE_TRIPS.get((line, direction, dest.id)))
        return any(
            end and goes_via(trips, line, direction, station.id, via_id, end) for end in ends
        )
