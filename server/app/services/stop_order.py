"""운행표의 정차 순서로 열차가 어느 역을 지나가는지 안다(외부 호출 없는 순수 함수).

급행으로 시작하는 경로는 방면이 옆 역이 아닌 다음 정차역이라, 실시간 방면 이름으로는 맞는 열차를
찾지 못한다(2026-12-19). 갈라지는 지선과 그 역 전에 끝나는 열차도 여기서 걸러진다.
"""

from functools import lru_cache

from app.services.trips import TripsData

_DAY_TYPES = (1, 2, 3)  # 지나는 길은 요일과 무관하므로 모두 본다
# 실측에는 두 운행이 이어지거나 순서가 뒤집힌 운행이 드물게 섞인다. 2026-12-18 운행표에서 그런
# 운행의 비율은 6% 아래, 실제 길(서지 않는 급행 포함)은 거의 모두 39% 위였다.
_MIN_SHARE = 0.1


@lru_cache(maxsize=32_768)  # 전 역의 [지금]이 묻는 것은 17,000가지다(2026-12-24 낮)
def goes_via(
    trips: TripsData, line: str, direction: str, from_id: str, via_id: str, dest_id: str
) -> bool:
    """`from_id`에서 탄 `dest_id`행 열차가 `via_id`를 지나는지(거기서 끝나는 것 포함).

    그 열차가 `via_id`에 서는지는 보지 않는다: 같은 길을 가는 열차 중 일부만 서도 된다.
    도착 답 하나에 30번 넘게 묻고 운행표가 같으면 답도 같아 기억해 둔다.
    """
    total = via = 0
    for day_type in _DAY_TYPES:
        day = trips.day(day_type)
        start, middle, end = (day.stop_index(x) for x in (from_id, via_id, dest_id))
        if start is None or middle is None or end is None:
            continue
        for p, pos in day.patterns_at(start):
            pattern = day.patterns[p]
            if (pattern.line, pattern.direction) != (line, direction):
                continue
            rest = day.stops_ahead(pattern, pos, end)
            if end not in rest:
                continue
            total += pattern.n_trips
            if middle in rest[: rest.index(end) + 1]:
                via += pattern.n_trips
    return total > 0 and via / total >= _MIN_SHARE
