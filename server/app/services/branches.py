"""본선과 같은 방향 이름을 쓰는 2호선 지선(성수 → 용답, 신도림 → 도림천)을 가른다."""

from app.models.schemas import ArrivalGroup
from app.services.station_index import Station, StationIndex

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


class Branches:
    def __init__(self, index: StationIndex):
        self._index = index

    def starts_here(self, group: ArrivalGroup, station: Station) -> bool:
        """이 역에서 출발하는 지선 열차의 묶음인지(방면이 지선의 첫 역)."""
        branch = BRANCH_STARTS.get((station.id, group.line))
        return bool(branch and group.towards and self._index.same_station(group.towards, branch))

    @staticmethod
    def splits(station: Station, line: str, direction: str) -> bool:
        """이 방향에 본선 열차와 이 역에서 출발하는 지선 열차가 섞이는지."""
        return BRANCH_TRAINS.get((station.id, line), ("",))[0] == direction

    def parts(self, station: Station, line: str, direction: str) -> tuple[bool, ...]:
        """이 방향에서 따로 볼 묶음들(지선인지). 지선이 갈라지지 않으면 본선 하나다."""
        return (False, True) if self.splits(station, line, direction) else (False,)

    def on_branch(
        self, station: Station, line: str, direction: str, destination: str | None
    ) -> bool:
        """이 역에서 출발하는 지선 열차인지 행선지로 본다."""
        if not destination or not self.splits(station, line, direction):
            return False
        return self._index.same_station(destination, BRANCH_TRAINS[(station.id, line)][1])
