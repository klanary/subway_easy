"""VM이 만든 실측 결과물(역 연결, B2 구간 시간)을 조회한다(설계 2026-11-17 §4.3).

외부 호출 없는 순수 모듈이다. 받기는 `measured_store`가 한다. 실측 시간표는 운행표(`trips`)에 있다.
statn_id는 결과물의 `stations`로 우리 역 id에 잇는다.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from app.core.clock import KST
from app.services.timetable import week_tag

# 서버용 사본(ml/publish.server_b1·server_b2)
B1_KIND, B1_VERSION = "b1-server", 1
B2_KIND, B2_VERSION = "b2-server", 1
_HOP_SERVICE_DAY_START_HOUR = 1  # 수집기는 01시 전 이벤트를 전날 운행일로 센다


# 위치 API만 방향을 거꾸로 적는 노선. 개화행을 도착 API와 시간표는 하행, 위치 API는 0(상행)이라고
# 한다. 2026-12-23~25에 다닌 1,274편 가운데 1,271편이 그랬고, 다른 노선은 한 편도 없었다.
_REVERSED_IN_POSITIONS = frozenset({"9호선"})


def directions(line: str) -> tuple[str, str]:
    """2호선은 내선·외선, 그 밖은 상행·하행(도착 API와 시간표의 표기)."""
    return ("내선", "외선") if line == "2호선" else ("상행", "하행")


def direction_name(line: str, code: int) -> str:
    """위치 API의 방향 번호를 도착 API와 시간표의 이름으로 바꾼다."""
    return directions(line)[code ^ (line in _REVERSED_IN_POSITIONS)]


def direction_code(line: str, direction: str) -> int:
    """`direction_name`의 반대. 수집 기록과 구간 시간은 위치 API의 번호로 적혀 있다."""
    return directions(line).index(direction) ^ (line in _REVERSED_IN_POSITIONS)


@dataclass(frozen=True)
class MeasuredData:
    as_of: date
    statn_of: Mapping[tuple[str, str], str]  # (호선, 우리 역 id) → statn_id
    hops: Mapping[str, Mapping[str, float]] = field(default_factory=dict)  # 표 이름 → 키 → 중앙값

    @classmethod
    def from_artifacts(cls, b1: dict, b2: dict | None) -> "MeasuredData":
        """형식이 맞지 않으면 ValueError."""
        if b1.get("kind") != B1_KIND or b1.get("version") != B1_VERSION:
            raise ValueError("B1 결과물 형식이 다릅니다")
        if b2 is not None and (b2.get("kind") != B2_KIND or b2.get("version") != B2_VERSION):
            raise ValueError("B2 결과물 형식이 다릅니다")
        statn_of: dict[tuple[str, str], str] = {}
        for station_key, station in (b1.get("stations") or {}).items():
            line, statn = station_key.split("|", 1)
            if station.get("station_id"):
                statn_of[(line, station["station_id"])] = statn
        hops = {}
        if b2 is not None:
            hops = {name: b2.get(name) or {} for name in ("hops_hour", "hops_day", "hops")}
        return cls(as_of=date.fromisoformat(b1["as_of"]), statn_of=statn_of, hops=hops)

    def hop_seconds(
        self, line: str, direction: str, from_id: str, to_id: str, *, express: bool, at: datetime
    ) -> float | None:
        """이웃한 두 역 사이 실측 이동 시간(중앙값). 시간대 → 요일 → 전체 순으로 있는 것."""
        a, b = self.statn_of.get((line, from_id)), self.statn_of.get((line, to_id))
        if a is None or b is None:
            return None
        local = at.astimezone(KST)
        day = local.date()
        if local.hour < _HOP_SERVICE_DAY_START_HOUR:
            day -= timedelta(days=1)
        base = f"{line}|{direction_code(line, direction)}|{a}|{b}|{1 if express else 0}"
        day_type = week_tag(day)
        for table, key in (
            ("hops_hour", f"{base}|{day_type}|{local.hour}"),
            ("hops_day", f"{base}|{day_type}"),
            ("hops", base),
        ):
            found = (self.hops.get(table) or {}).get(key)
            if found:
                return float(found)
        return None
