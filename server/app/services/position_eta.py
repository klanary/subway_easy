"""열차 위치 + 실측 구간 시간으로 이 역 도착 시각을 계산한다(설계 2026-11-22 §6, 방식 A).

외부 호출이 없는 순수 함수다.
서버(`ArrivalService`)와 되돌려 보기(`ml/now_eval.py`, `ml/position_eval.py`)가 같이 쓴다.

- 경로는 실측 운행 패턴(`TripsData`)으로 찾는다: 같은 호선·방향이고 지금 역 뒤에 목적역이 오며,
  그 패턴의 운행 중 급행 여부·행선지가 이 열차와 같은 것이 있는 패턴만 본다. 경로가 둘 이상 갈리면
  (갈래) 계산하지 않는다. 다만 몇 대의 기록에 역이 빠진 것뿐이면 거의 모두가 다니는 길을 쓴다.
- 구간 시간은 `MeasuredData.hop_seconds`(도착 → 다음 도착, 정차 포함).
  하나라도 없으면 계산하지 않는다.
"""

from collections import Counter
from datetime import datetime, timedelta
from functools import lru_cache

from app.core.clock import KST
from app.services.measured import MeasuredData
from app.services.normalize import normalize_station_name
from app.services.position_service import TrainPosition
from app.services.timetable import week_tag
from app.services.trips import DayTrips, TripsData

# 위치 행의 지금 역에 도착하는(했던) 시각 = seen_at + lead_sec(호선, 상태).
# 구간 시간은 도착 → 다음 도착이라 정차가 들어 있다. 그래서 이미 떠난(2) 열차는 서 있던 만큼
# 앞당긴다. 2026-12-22·23 전 노선 되돌려 보기: 빼지 않으면 다음 역 예상이 노선에 따라 43~91초
# 늦고, 빼면 오차의 중앙값이 3초 안이다. 이동 중인 열차가 다음 역 "출발"로 먼저 잡히는 일은
# 0.2% 아래였다.
_ENTERING_SEC = 20  # 진입(0) → 도착
_DWELL_SEC = 60  # 출발이 기록되지 않아 정차를 모르는 노선
# 호선별 정차 시간의 중앙값(2026-12-22·23 수집 기록)
_DWELL_BY_LINE: dict[str, int] = {
    "1호선": 77, "2호선": 76, "3호선": 65, "4호선": 71, "5호선": 61, "6호선": 62, "7호선": 62,
    "8호선": 59, "9호선": 72, "GTX-A": 70, "공항철도": 54, "신림선": 43, "신분당선": 90,
    "우이신설선": 45,
}  # fmt: skip
_LEFT_PREVIOUS_SEC = 60  # 전역출발(3) → 도착. 5·6호선에만 온다(5호선 중앙값 58초)
_LEFT_PREVIOUS_BY_LINE: dict[str, int] = {"6호선": 40}
_MAIN_PATH_SHARE = 0.95  # 이만큼의 운행이 같은 길이면 나머지의 빠진 역은 기록 누락으로 본다
_SERVICE_DAY_START_HOUR = 1  # 01시 전은 전날 운행
# [지금]은 이보다 오래된 위치를 쓰지 않는다. 값을 바꿔 잰 결과는 docs/ml/2026-12-25-now-eval.md
NOW_POSITION_MAX_AGE_SEC = 300


def _same_name(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return normalize_station_name(a).id == normalize_station_name(b).id


def lead_sec(line: str, status: int) -> int:
    """위치가 찍힌 때부터 그 역 도착까지 남은 초. 이미 떠난 열차는 음수다."""
    if status == 0:
        return _ENTERING_SEC
    if status == 2:
        return -_DWELL_BY_LINE.get(line, _DWELL_SEC)
    if status == 3:
        return _LEFT_PREVIOUS_BY_LINE.get(line, _LEFT_PREVIOUS_SEC)
    return 0


def day_type_at(now: datetime) -> int:
    local = now.astimezone(KST)
    day = local.date()
    if local.hour < _SERVICE_DAY_START_HOUR:
        day -= timedelta(days=1)
    return week_tag(day)


@lru_cache(maxsize=8192)
def path_between(
    day: DayTrips,
    line: str,
    direction: str,
    from_id: str,
    to_id: str,
    *,
    dest_name: str | None,
    express: bool,
) -> list[str] | None:
    """`from_id` → `to_id` 정차 목록(양 끝 포함). 없거나 갈래로 갈리면 None.

    요청마다 노선의 열차 수만큼 부르므로 같은 질문은 기억해 둔다.
    운행표가 바뀌면 다른 DayTrips라 새로 찾는다.
    돌려준 목록은 고치지 않는다.
    """
    start, end = day.stop_index(from_id), day.stop_index(to_id)
    if start is None or end is None:
        return None
    found: Counter[tuple[int, ...]] = Counter()  # 정차 목록 → 운행 수
    for p, pos in day.patterns_at(start):
        pattern = day.patterns[p]
        if pattern.line != line or pattern.direction != direction:
            continue
        try:
            later = pattern.stops.index(end, pos + 1)
        except ValueError:
            continue
        n = sum(
            pattern.trip_meta(t).express == express
            and (dest_name is None or _same_name(pattern.trip_meta(t).dest, dest_name))
            for t in range(pattern.n_trips)
        )
        if n:
            found[pattern.stops[pos : later + 1]] += n
    if not found:
        return None
    stops, n = found.most_common(1)[0]
    if len(found) > 1 and (
        n < _MAIN_PATH_SHARE * found.total() or not all(set(other) <= set(stops) for other in found)
    ):
        return None
    return [day.station_id(s) for s in stops]


def now_eta(
    pos: TrainPosition,
    target_id: str,
    *,
    trips: TripsData,
    measured: MeasuredData,
    now: datetime,
) -> datetime | None:
    """[지금]에 보일 도착 시각. 위치가 오래됐거나 계산할 수 없으면 None.

    None이면 부르는 쪽은 문구 어림을 쓴다.

    서버(`ArrivalService`)와 채점(`ml/now_eval.py`)이 같이 쓴다.
    """
    age = now - (pos.stamped_at or pos.seen_at)
    if age.total_seconds() > NOW_POSITION_MAX_AGE_SEC:
        return None
    return estimate_arrival(pos, target_id, trips=trips, measured=measured, now=now)


def estimate_arrival(
    pos: TrainPosition,
    target_id: str,
    *,
    trips: TripsData,
    measured: MeasuredData,
    now: datetime,
) -> datetime | None:
    """이 열차가 `target_id`에 도착할 시각. 계산할 수 없으면 None."""
    if _same_name(pos.dest_name, target_id):
        return None  # 이 역에서 끝나는 열차는 탈 수 없다
    at_current = pos.seen_at + timedelta(seconds=lead_sec(pos.line, pos.status))
    if pos.station_id == target_id:
        if pos.status == 2:
            return None  # 이미 떠났다
        return max(now, at_current)
    day = trips.day(day_type_at(now))
    path = path_between(
        day,
        pos.line,
        pos.direction,
        pos.station_id,
        target_id,
        dest_name=pos.dest_name,
        express=pos.express,
    )
    if path is None:
        return None
    total = 0.0
    for a, b in zip(path, path[1:], strict=False):
        hop = measured.hop_seconds(pos.line, pos.direction, a, b, express=pos.express, at=now)
        if hop is None:
            return None
        total += hop
    return max(now, at_current + timedelta(seconds=total))
