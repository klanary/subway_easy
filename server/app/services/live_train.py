"""이 역에 올 열차 한 대를 위치와 운행표로 셈한다(외부 호출 없는 순수 함수).

도착 API는 이 역에 서지 않는 급행과 이미 떠난 열차도 준다. 초 단위 시간이 없는 열차에는
"[5]번째 전역" 같은 문구만 있다. 역마다 2분으로 센 이 문구 어림은 자주 몇 분씩 이르다.
또 방향마다 몇 대만 주고 그 사이의 열차를 자주 빠뜨린다.
"""

from datetime import datetime, timedelta
from itertools import pairwise

from app.models.schemas import Train
from app.services.measured import MeasuredData
from app.services.position_eta import day_type_at, now_eta, planned_arrival, planned_at
from app.services.position_service import TrainPosition
from app.services.stop_order import goes_via
from app.services.trips import PlannedRun, TripsData

# 온 지 이만큼 지났고 운행표의 출발 시각도 지난 열차는 떠난 것으로 본다. 코레일 노선은 출발을
# 알려 주지 않는다. 2분 넘게 서 있던 열차는 노선에 따라 0.1~8%였다(2026-12-20~24 수집 기록).
STANDS_AT_MOST = timedelta(seconds=120)
# 첫 역을 떠난 열차가 위치에 나타나기까지 이만큼은 기다려 준다.
SEEN_WITHIN = timedelta(seconds=60)
_HERE = (0, 1)  # 진입, 도착
_DEPARTED = 2


def corrected(
    train: Train,
    station_id: str,
    line: str,
    direction: str,
    current_id: str | None,
    pos: TrainPosition | None,
    *,
    trips: TripsData,
    measured: MeasuredData,
    now: datetime,
    keep_seconds: bool = True,
) -> Train | None:
    """바로잡은 열차. 이 역에서 탈 수 없는 열차면 None.

    `current_id`는 도착 API가 말한 열차의 지금 역이고, `pos`는 위치 API가 말한 같은 열차다.
    위치로 셈하고, 못 하면 운행표에서 같은 번호의 시각을 쓴다. 서울시가 초 단위로 준 시간은
    `keep_seconds`면 그대로 두고, 아니면 위치로 셈하지 못할 때만 쓴다.
    """
    run = trips.day(day_type_at(now)).run_by_no(line, direction, train.train_no)
    if run is not None and _passes_by(trips, run, station_id):
        return None
    if train.remaining_sec is None or (train.exact and keep_seconds):
        return train
    if _has_left(station_id, train.made_at if current_id == station_id else None, pos, run, now):
        return None
    eta = now_eta(pos, station_id, trips=trips, measured=measured, now=now) if pos else None
    basis = "position"
    if eta is None and train.exact:
        return train
    if eta is None:
        near = now + timedelta(seconds=train.remaining_sec)
        eta = _planned_eta(run, station_id, current_id, near, now)
        if run is None or eta is None:
            return train
        basis = "measured" if run.meta.source == "measured" else "timetable"
    left = int((eta - now).total_seconds())
    return train.model_copy(update={"remaining_sec": left, "basis": basis})


def unlisted(
    pos: TrainPosition,
    station_id: str,
    *,
    trips: TripsData,
    measured: MeasuredData,
    now: datetime,
) -> Train | None:
    """도착 API가 빠뜨린 열차를 위치로 셈한 것.

    없는 열차를 만들지 않게, 운행표에서 같은 번호가 이 역에 서고 시각도 셈할 수 있을 때만 준다.
    """
    run = trips.day(day_type_at(now)).run_by_no(pos.line, pos.direction, pos.train_no)
    if run is None or station_id not in run.stops or _has_left(station_id, None, pos, run, now):
        return None
    eta = now_eta(pos, station_id, trips=trips, measured=measured, now=now)
    if eta is None:
        return None
    return Train(
        destination=pos.dest_name,
        remaining_sec=int((eta - now).total_seconds()),
        message=f"{eta:%H:%M} 도착 예정",
        is_last=pos.last,
        is_express=pos.express,
        train_no=pos.train_no,
        basis="position",
        exact=False,
    )


def yet_to_leave(
    line: str, direction: str, train_no: str | None, *, trips: TripsData, now: datetime
) -> bool:
    """운행표의 이 열차가 아직 첫 역을 떠나지 않았는지. 떠났다면 위치에 있어야 한다."""
    run = trips.day(day_type_at(now)).run_by_no(line, direction, train_no)
    return run is not None and planned_at(now, run.deps[0]) >= now - SEEN_WITHIN


def _passes_by(trips: TripsData, run: PlannedRun, station_id: str) -> bool:
    """이 역에 서지 않고 지나가는 급행인지.

    운행표에 어느 열차도 서지 않는 역(능곡·대곡)은 자료가 없는 것이라 지나간다고 하지 않는다.
    """
    if not run.meta.express or station_id in run.stops:
        return False
    return any(
        goes_via(trips, run.line, run.direction, a, station_id, b) for a, b in pairwise(run.stops)
    )


def _has_left(
    station_id: str,
    said_here_at: datetime | None,
    pos: TrainPosition | None,
    run: PlannedRun | None,
    now: datetime,
) -> bool:
    """`said_here_at`은 도착 API가 이 역에 와 있다고 한 때다."""
    here = run.stops.index(station_id) if run and station_id in run.stops else None
    came = [said_here_at] if said_here_at is not None else []  # 이 역에 온 것을 안 때
    if pos is not None and pos.station_id == station_id:
        if pos.status == _DEPARTED:
            return True
        if pos.status in _HERE:
            came.append(pos.seen_at)
    elif pos is not None and run is not None and here is not None:
        beyond = run.stops[here + 1 :]
        if run.stops[0] == run.stops[-1]:
            # 한 바퀴를 도는 2호선은 끝 무렵의 열차가 앞쪽 역으로 다시 온다. 막 지난 것만 본다.
            beyond = beyond[: len(run.stops) // 3]
        if pos.station_id in beyond:
            return True
    if not came or now - min(came) <= STANDS_AT_MOST:
        return False
    return run is None or here is None or now >= planned_at(now, run.deps[here])


def _planned_eta(
    run: PlannedRun | None,
    station_id: str,
    current_id: str | None,
    near: datetime,
    now: datetime,
) -> datetime | None:
    """운행표의 도착 시각. 열차가 다음 정차역에도 아직 못 갔으면 거기서 오는 시간만큼은 남았다."""
    planned = planned_arrival(run, station_id, near=near, now=now)
    if run is None or planned is None or current_id == station_id:
        return None
    here = run.stops.index(station_id)
    if current_id in run.stops[:here]:
        following = run.stops.index(current_id) + 1
        return max(planned, now + timedelta(seconds=run.arrs[here] - run.arrs[following]))
    return planned if planned >= now else None
