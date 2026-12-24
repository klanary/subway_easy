"""신분당선: 여러 날의 운행을 통째로 묶어 운행표의 열차 한 대로 만든다(`ml/pass_groups.py`).

운행 이름은 날마다 다르고, 실제 열차도 날마다 1~3분씩 다르게 다닌다. 그래서 운행마다
기준 시각을 구해 240초 안에서 가장 가까운 묶음에 붙인다(설계 §6.4).
"""

import random

from ml.b1 import Departure
from ml.pass_groups import group_passes
from tests.ml_helpers import weekdays

LINE = "신분당선"
H8 = 8 * 3600
HOP = 120  # 역 사이 2분
ABCD = ("A", "B", "C", "D")


def run(day, start, name, *, stations=ABCD, dest="D행"):
    """운행 하나가 stations를 차례로 떠나는 시각(평일, 하행 1)."""
    return [
        Departure(day, 1, LINE, 1, statn, name, start + i * HOP, False, dest, 0)
        for i, statn in enumerate(stations)
    ]


def daily(days, start, *, shifts=None, prefix="", **kw):
    """날마다 이름이 다른 운행 하나. i번째 날은 shifts[i]초 늦게 떠난다."""
    shifts = shifts or [0] * len(days)
    return [
        p
        for i, (day, shift) in enumerate(zip(days, shifts, strict=True))
        for p in run(day, start + shift, f"{prefix}{day.day}-{i:02d}", **kw)
    ]


def group(points, *, min_days=3, stale_days=None, active=None):
    return group_passes(points, min_days=min_days, stale_days=stale_days, active=active)


def test_small_daily_shifts_join_into_one_group():
    days = weekdays(5)
    [g] = group(daily(days, H8, shifts=[0, 60, -60, 120, 30]))
    assert g.days == tuple(days)
    assert g.stations == {s: H8 + 30 + i * HOP for i, s in enumerate(ABCD)}


def test_more_than_240_seconds_is_another_run():
    days = weekdays(6)
    assert len(group(daily(days, H8, shifts=[0, 0, 0, 240, 240, 240]))) == 1
    assert len(group(daily(days, H8, shifts=[0, 0, 0, 241, 241, 241]))) == 2


def test_one_run_per_day_in_a_group():
    days = weekdays(5)
    points = daily(days, H8, prefix="a") + daily(days, H8 + 180, prefix="b")
    assert [g.base for g in group(points)] == [H8, H8 + 180]


def test_seen_on_less_than_half_of_days_is_dropped():
    days = weekdays(8)
    regular = daily(days, H8, prefix="r")
    early = daily(days[:3], H8 + 600, prefix="e")  # 여드레 가운데 첫 사흘만
    late = daily(days[5:], H8 + 1200, prefix="l")  # 여섯째 날부터 사흘
    assert [g.base for g in group(regular + early + late)] == [H8, H8 + 1200]


def test_unseen_for_three_days_is_dropped():
    days = weekdays(8)
    regular = daily(days, H8, prefix="r")
    gone3 = daily(days[:5], H8 + 600, prefix="g")  # 마지막 사흘 안 보임
    gone2 = daily(days[:6], H8 + 1200, prefix="h")  # 마지막 이틀 안 보임
    points = regular + gone3 + gone2
    assert [g.base for g in group(points, stale_days=3)] == [H8, H8 + 1200]
    assert len(group(points, stale_days=None)) == 3


def test_days_without_collection_are_not_counted():
    days = weekdays(8)
    points = daily(days, H8, prefix="r") + daily(days[:5], H8 + 600, prefix="m")
    collected = set(days[:5])  # 그 시간대 수집이 마지막 사흘 빠졌다
    kept = group(points, stale_days=3, active=lambda base: collected)
    assert [g.base for g in kept] == [H8, H8 + 600]
    dropped = group(points, stale_days=3, active=lambda base: set(days))
    assert [g.base for g in dropped] == [H8]


def test_station_times_use_the_last_five_days():
    days = weekdays(10)
    [g] = group(daily(days, H8, shifts=[0] * 5 + [200] * 5))  # 열흘 모두면 중앙값이 +100
    assert g.stations["A"] == H8 + 200


def test_station_seen_on_less_than_half_of_the_days_is_left_out():
    # 역도 시각·행선지처럼 묶음이 보인 최근 5일로 정한다(설계 §6.4 넷째 규칙, 최종 리뷰).
    five = (*ABCD, "E")
    days = weekdays(6)
    rare = daily(days[:2], H8, stations=five) + daily(days[2:], H8)  # 최근 5일 중 E는 하루
    assert "E" not in group(rare)[0].stations
    days = weekdays(4)
    half = daily(days[:2], H8, stations=five) + daily(days[2:], H8)  # 나흘 중 E는 이틀
    assert group(half)[0].stations["E"] == H8 + 4 * HOP


def test_stations_follow_a_destination_change():
    # 광교행이던 열차가 정자행으로 바뀌면, 행선지와 함께 정자 너머의 역도 빠져야 한다.
    # 옛 날이 더 많아도 정자 너머 역이 옛 시각으로 남으면 안 된다(2026-12-18 최종 리뷰).
    days = weekdays(10)
    old = daily(days[:6], H8, prefix="o", stations=("A", "B", "C", "D", "E"), dest="F행")
    new = daily(days[6:], H8, prefix="n", stations=("A", "B", "C"), dest="D행")  # D가 새 종착역
    [g] = group(old + new)
    assert g.dest_name == "D행"
    assert g.stations == {"A": H8, "B": H8 + HOP, "C": H8 + 2 * HOP}


def test_lonely_last_run_is_dropped():
    days = weekdays(3)
    evening = [
        p
        for k, start in enumerate(range(22 * 3600, 23 * 3600 + 20 * 60 + 1, 600))
        for p in daily(days, start, prefix=f"e{k}")
    ]  # 22:00~23:20, 10분마다
    late = daily(days, 24 * 3600 + 27 * 60, prefix="z")  # 24:27에 한 대
    bases = [g.base for g in group(evening + late)]
    assert len(bases) == 9
    assert bases[-1] == 23 * 3600 + 20 * 60
    assert [g.base for g in group(late)] == [24 * 3600 + 27 * 60]  # 하나뿐이면 남긴다


def test_destination_is_per_group():
    days = weekdays(3)
    points = daily(days, H8, prefix="a", dest="광교행") + daily(
        days, H8 + 600, prefix="b", dest="정자행"
    )
    assert [g.dest_name for g in group(points)] == ["광교행", "정자행"]


def test_input_order_does_not_matter():
    days = weekdays(5)
    points = (
        daily(days, H8, shifts=[0, 60, -60, 120, 30], prefix="a")
        + daily(days, H8 + 180, prefix="b")
        + daily(days[:3], H8 + 900, prefix="c")
    )
    shuffled = points[:]
    random.Random(3).shuffle(shuffled)
    assert len(group(points)) == 3
    assert group(shuffled) == group(points)


def test_close_runs_that_rarely_share_a_day_are_one_train():
    """날마다 두 시각 가운데 하나로 다닌 열차를 두 대로 만들지 않는다.

    2026-12-24 정자 하행: 10:04(어떤 날)와 10:06(다른 날)이 함께 시간표에 들어가, 오지 않는
    10:06 열차가 보였다.
    """
    days = weekdays(9)
    early = daily([days[0], *days[1::2]], H8, prefix="a")
    late = daily([days[0], *days[2::2]], H8 + 150, prefix="b")
    [g] = group(early + late)
    assert g.base == H8 + 150  # 보인 날 수가 같으면 최근에 보인 쪽


def test_the_train_seen_on_more_days_stays():
    days = weekdays(9)
    early = daily([days[0], *days[3:]], H8, prefix="a")
    late = daily(days[:5], H8 + 150, prefix="b")
    [g] = group(early + late)
    assert g.base == H8


def test_a_train_added_later_is_judged_from_its_first_day():
    """새로 생긴 열차는 생긴 뒤의 날만 견준다."""
    days = weekdays(9)
    points = daily(days, H8, prefix="a") + daily(days[6:], H8 + 150, prefix="b")
    assert [g.base for g in group(points)] == [H8, H8 + 150]


def test_close_trains_that_run_together_both_stay():
    """배차가 짧아도 같은 날 함께 다니는 두 열차는 그대로 둔다. 하루 빠진 날이 있어도 같다."""
    days = weekdays(8)
    points = daily(days, H8, prefix="a") + daily(days[1:], H8 + 120, prefix="b")
    assert [g.base for g in group(points)] == [H8, H8 + 120]
