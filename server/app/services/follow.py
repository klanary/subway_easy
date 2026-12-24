"""앱에서 고른 열차를 실시간 도착에서 찾아 따라간다(외부 호출 없는 순수 함수).

서버는 따라가는 열차를 기억하지 않는다. 앱이 지난 답의 번호와 예상 시각을 다시 보낸다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.models.schemas import FollowedTrain, Train

# 고른 시각에서 이만큼 안에 오는 열차만 그 열차로 본다.
# 2호선 본선은 평일 엿새 기록의 82~91%가 4분 안이다.
_NEAR = timedelta(minutes=4)
_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True, slots=True)
class Follow:
    train_no: str | None  # 고른 열차의 운행표 번호
    departs_at: datetime  # 고른 출발 시각
    live_no: str | None = None  # 지난번에 찾은 실시간 번호
    expected_at: datetime | None = None  # 지난번에 답한 도착 시각


def find_followed(
    line: str, trains: Sequence[Train], follow: Follow, now: datetime
) -> FollowedTrain:
    """`trains`에서 고른 열차를 찾는다. 채워 넣은 시간표 열차는 보지 않는다."""
    live = [
        (now + timedelta(seconds=t.remaining_sec), t)
        for t in trains
        if t.basis in ("realtime", "position") and t.remaining_sec is not None
    ]
    if line == "2호선" and (follow.train_no or "").startswith("2"):
        return _by_time(live, follow, now)
    key = _digits(follow.train_no)
    return _answer(next((x for x in live if key and _digits(x[1].train_no) == key), None), now)


def _by_time(live: list[tuple[datetime, Train]], follow: Follow, now: datetime) -> FollowedTrain:
    """2호선 본선(시간표 번호가 2로 시작)은 번호 대신 시각으로 찾는다.

    실시간 번호가 낮부터 시간표와 10분 넘게 어긋나고 첫 자리도 자주 바뀐다(2026-12-22).
    지선(1·5로 시작)은 번호가 맞는다.
    """
    followed = None
    if follow.live_no and follow.expected_at:
        # 첫 자리는 운행 중에도 바뀌므로 뒤 세 자리로 알아본다.
        tail = follow.live_no[-3:]
        followed = next((x for x in live if (x[1].train_no or "")[-3:] == tail), None)
        # 도착 직전에 목록에서 빠지기도 해서 1분 전부터는 온 것으로 본다(다음 열차로 넘어가지 않게).
        if followed is None and now >= follow.expected_at - _MINUTE:
            return FollowedTrain(state="left")
    # 마지막 열차가 고른 시각보다 1분 넘게 이르면 더 가까운 열차가 아직 안 보이는 것일 수 있다.
    if any(when >= follow.departs_at - _MINUTE for when, _ in live):
        nearest = min(live, key=lambda x: abs(x[0] - follow.departs_at))
        if abs(nearest[0] - follow.departs_at) <= _NEAR:
            return _answer(nearest, now)
    return _answer(followed, now)


def _answer(found: tuple[datetime, Train] | None, now: datetime) -> FollowedTrain:
    if found is None:
        return FollowedTrain(state="scheduled")
    when, train = found
    return FollowedTrain(
        state="live",
        remaining_sec=int((when - now).total_seconds()),
        destination=train.destination,
        live_no=train.train_no,
    )


def _digits(train_no: str | None) -> str:
    """견줄 때 쓰는 번호: 글자와 앞의 0을 뗀다("E9730" = "9730", "K142" = "0142").

    운행표 번호에만 글자가 붙는 노선이 있다(1·3·4·9호선). 한 노선 안에서 숫자가 겹치는 열차는
    없다(2026-12-22 운행표).
    """
    return "".join(c for c in train_no or "" if c.isdigit()).lstrip("0")
