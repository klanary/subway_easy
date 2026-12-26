"""채점 도구가 건너뛴 열차를 맞게 세는지."""

import pytest

from app.models.schemas import Train
from tests.screen_eval import Slot, Stop, slots

T = 1000  # 녹화한 순간


def shown(no: str, sec: int) -> Train:
    return Train(destination="", remaining_sec=sec, message="", is_last=False, is_express=False,
                 train_no=no)  # fmt: skip


def came(no: str, sec: int) -> Stop:
    return Stop(T + sec, None, T + sec, no)


@pytest.mark.parametrize(
    "between, skipped",
    [
        ([came("2", 300)], True),
        ([came("2", 80)], True),
        ([came("2", 580)], False),  # 1분 안에 이어 온 두 열차는 순서를 따지지 않는다
        ([], False),
    ],
)
def test_train_that_came_between_is_skipped(between, skipped):
    real = [came("1", 100), *between, came("3", 600)]
    first, second = slots("1호선", [shown("K3", 610), shown("0001", 90)], real, T)
    assert first == Slot("1호선", 0, False, -10)
    assert second == Slot("1호선", 1, skipped, 10)


def test_train_that_never_came_has_no_error():
    (only,) = slots("1호선", [shown("9", 400)], [came("1", 100)], T)
    assert only == Slot("1호선", 0, True, None)


def test_third_train_on_screen_is_not_skipped():
    real = [came("1", 100), came("2", 300), came("3", 600)]
    trains = [shown("1", 100), shown("3", 280), shown("2", 700)]
    assert [s.skipped for s in slots("1호선", trains, real, T)] == [False, False]
