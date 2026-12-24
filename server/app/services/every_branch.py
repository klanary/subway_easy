"""갈라지는 방향에서 행선지마다 한 대씩 보이게 더할 열차를 고른다(2026-12-25).

앞의 두 대가 모두 하남검단산행이면 마천으로 가는 사람은 탈 열차를 볼 수 없다.
"""

from collections.abc import Callable
from datetime import datetime, timedelta

from app.models.schemas import TimetableTrain, Train
from app.services.station_index import Station
from app.services.timetable_fill import (
    AT_SAME_TRAIN_SEC,
    BRANCH_LOOKAHEAD,
    TimetableFill,
    timetable_train,
)
from app.services.towards import Towards

# 보이는 마지막 열차보다 이만큼 넘게 늦으면 더하지 않는다(밤에 내일 첫차가 끼지 않게).
WITHIN = timedelta(hours=1)
# 용산행 급행이 상봉을 건너뛰어 운행표로는 갈라지는 것처럼 보이지만 같은 길이다(2026-12-25).
ONE_WAY_LINES = frozenset({"경춘선"})
# (역, 호선, 행선지): 갈래로 보지 않는 열차. 마천 쪽에서 강동을 건너뛰어 상일동으로 가는 밤 운행이
# 둔촌동 하행 시간표에 있다.
NOT_A_BRANCH = frozenset({("둔촌동", "5호선", "상일동")})

Passes = Callable[[str, str], bool]  # (행선지, 역) → 그 행선지 열차가 그 역을 지나는지


def uncovered[T: (Train, TimetableTrain)](
    shown: list[T], waiting: list[T], passes: Passes
) -> list[T]:
    """`waiting` 가운데 보이는 열차로는 닿지 못하는 행선지의 첫 열차들.

    길이 갈라지지 않으면 더하지 않는다: 가다가 먼저 끝나는 열차(구파발행·대화행)는 갈래가 아니다.
    """
    ends = {t.destination for t in [*shown, *waiting] if t.destination}
    known = {d for d in ends if passes(d, d)}
    if not any(not passes(a, b) and not passes(b, a) for a in known for b in known):
        return []
    added: list[T] = []
    for train in waiting:
        if train.destination in known and not any(
            passes(t.destination, train.destination) for t in [*shown, *added] if t.destination
        ):
            added.append(train)
    return added


def _until(first: datetime, last: datetime) -> datetime:
    """이때까지 오는 열차만 더한다. 보이는 열차끼리도 멀면(밤의 내일 첫차) 첫 열차에서 센다."""
    return min(last, first + WITHIN) + WITHIN


class EveryBranch:
    def __init__(self, fill: TimetableFill, towards: Towards):
        self._fill = fill
        self._towards = towards

    def extra(
        self,
        station: Station,
        line: str,
        direction: str,
        shown: list[Train],
        waiting: list[Train],
        now: datetime,
    ) -> list[Train]:
        """`shown`에 더할 열차. `waiting`(두 대로 잘린 나머지)에서 찾고, 없으면 시간표에서."""
        times = [t.remaining_sec for t in shown if t.remaining_sec is not None]
        if not times or line in ONE_WAY_LINES:
            return []
        until = _until(now + timedelta(seconds=min(times)), now + timedelta(seconds=max(times)))
        live = [
            (now + timedelta(seconds=t.remaining_sec), t)
            for t in [*shown, *waiting]
            if t.basis in ("realtime", "position") and t.remaining_sec is not None
        ]
        # 실시간으로 아는 때까지는 실시간을 믿는다: 거기 없는 시간표 열차는 이미 떠났을 수 있다.
        last = max([*times, *(t.remaining_sec or 0 for t in waiting)])
        after = now + timedelta(seconds=last + (AT_SAME_TRAIN_SEC if live else 1))
        planned = self._planned(station, line, direction, after, until)
        later = [timetable_train(t, now) for t in self._fill.not_live(planned, live)]
        return uncovered(shown, [*waiting, *later], self._passes(station, line, direction))

    def extra_departures(
        self, station: Station, line: str, direction: str, shown: list[TimetableTrain]
    ) -> list[TimetableTrain]:
        """시간표 열차 `shown`(이른 순서)에 더할 열차."""
        if not shown or line in ONE_WAY_LINES:
            return []
        after = shown[-1].departs_at + timedelta(seconds=1)
        until = _until(shown[0].departs_at, shown[-1].departs_at)
        waiting = self._planned(station, line, direction, after, until)
        return uncovered(shown, waiting, self._passes(station, line, direction))

    def _planned(
        self, station: Station, line: str, direction: str, after: datetime, until: datetime
    ) -> list[TimetableTrain]:
        return [
            t
            for t in self._fill.departures(station, line, direction, False, after, BRANCH_LOOKAHEAD)
            if t.departs_at <= until and (station.id, line, t.destination) not in NOT_A_BRANCH
        ]

    def _passes(self, station: Station, line: str, direction: str) -> Passes:
        answers: dict[tuple[str, str], bool] = {}

        def passes(destination: str, via: str) -> bool:
            key = (destination, via)
            if key not in answers:
                answers[key] = self._towards.passes(station, line, direction, destination, via)
            return answers[key]

        return passes
