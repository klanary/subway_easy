"""고른 열차 따라가기. 앱의 시험(CommuteSessionTest, 2026-12-22)을 서버로 옮겼다."""

from datetime import datetime, timedelta

import pytest

from app.core.clock import KST
from app.models.schemas import Train
from app.services.follow import Follow, find_followed

START = datetime(2026, 12, 22, 8, 0, tzinfo=KST)
DEPARTS = 900  # 고른 출발: 08:15


def at(sec):
    return START + timedelta(seconds=sec)


def find(now, *trains, no="2187", line="2호선", live_no=None, expected=None, basis="realtime"):
    """`trains`는 (번호, 오는 때)이고 시각은 모두 START부터 초다. 답은 (상태, 오는 때, 번호)."""
    rows = [
        Train(destination="성수", remaining_sec=sec - now, message="", is_last=False,
              is_express=False, train_no=n, basis=basis)
        for n, sec in trains
    ]  # fmt: skip
    follow = Follow(no, at(DEPARTS), live_no, None if expected is None else at(expected))
    found = find_followed(line, rows, follow, at(now))
    when = None if found.remaining_sec is None else now + found.remaining_sec
    return found.state, when, found.live_no


SCHEDULED = ("scheduled", None, None)
LEFT = ("left", None, None)


def test_line_2_follows_the_train_nearest_to_the_chosen_time():
    # 번호가 같은 2187보다 시각이 가까운 3185를 고른다. 2호선 본선의 실시간 번호는 시간표와 다르다.
    assert find(300, ("8183", 760), ("3185", 960), ("2187", 1_700)) == ("live", 960, "3185")


def test_line_2_uses_the_chosen_time_when_no_train_is_near():
    assert find(300, ("8185", 600), ("2201", 1_700)) == SCHEDULED


def test_line_2_waits_until_the_chosen_train_can_be_seen():
    # 마지막 실시간 열차가 고른 시각보다 이르면 더 가까운 열차가 뒤에 있을 수 있다.
    assert find(600, ("2181", 620), ("3183", 720)) == SCHEDULED
    assert find(630, ("3183", 720), ("8185", 930)) == ("live", 930, "8185")


def test_line_2_does_not_slip_to_the_next_train_after_one_leaves():
    # 3187이 떠났다. 8189도 고른 시각에서 4분 안이지만 그 열차가 아니다.
    assert find(880, ("8189", 1_050), live_no="3187", expected=870) == LEFT
    assert find(700, ("8189", 1_050), live_no="3187", expected=870) == ("live", 1_050, "8189")


def test_line_2_keeps_following_a_train_that_runs_late():
    # 4분 넘게 늦어졌고 번호의 첫 자리도 바뀌었다.
    assert find(700, ("2187", 1_200), live_no="3187", expected=1_100) == ("live", 1_200, "2187")
    assert find(700, ("2187", 1_200)) == SCHEDULED


def test_branches_and_other_lines_match_by_number():
    trains = (("1199", 900), ("1201", 1_200))
    assert find(300, *trains, no="1201") == ("live", 1_200, "1201")
    trains = (("2199", 900), ("2201", 1_200))
    assert find(300, *trains, no="2201", line="수인분당선") == ("live", 1_200, "2201")


@pytest.mark.parametrize(
    ("scheduled", "live"),
    [("E9730", "9730"), ("K142", "0142"), ("S95", "0095"), ("3157K", "3157"), ("A2181", "A2181")],
)
def test_numbers_match_without_letters_and_leading_zeros(scheduled, live):
    # 운행표에는 노선에 따라 글자가 붙고 실시간에는 숫자만 온다(2026-12-22).
    assert find(0, (live, 940), no=scheduled, line="9호선") == ("live", 940, live)


@pytest.mark.parametrize(("scheduled", "live"), [("E", "K"), (None, None), ("5301", "5299")])
def test_other_numbers_never_match(scheduled, live):
    assert find(0, (live, 840), no=scheduled, line="5호선") == SCHEDULED


def test_timetable_trains_are_not_followed():
    # 채워 넣은 시간표 열차의 번호를 따라가면, 실시간이 나타날 때 떠난 것으로 잘못 본다.
    assert find(300, ("2187", 900), basis="timetable") == SCHEDULED
