"""도착 API에 온 열차 한 대를 위치와 운행표로 바로잡기."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest

from app.core.clock import KST
from app.models.schemas import Train
from app.services.live_train import corrected, unlisted, yet_to_leave
from app.services.measured import MeasuredData, direction_code
from app.services.position_service import TrainPosition
from app.services.trips import TripsData

NOW = datetime(2026, 11, 3, 8, 0, 0, tzinfo=KST)  # 화요일
LINE, WAY = "1호선", "하행"
STATIONS = ["가", "나", "다", "라", "마", "빠진역"]


def times(*arrivals: str) -> list[int]:
    """역마다 (도착, 30초 뒤 출발)."""
    out = []
    for text in arrivals:
        hour, minute = text.split(":")
        at = int(hour) * 3600 + int(minute) * 60
        out += [at, at + 30]
    return out


def trips(source: int = 0, line: str = LINE) -> TripsData:
    """일반 K101은 가~마 모든 역에, 급행 K901은 가·라·마에만 선다."""
    local = ["K101", False, "마", source, False, times("7:50", "7:54", "8:00", "8:06", "8:10")]
    express = ["K901", True, "마", source, False, times("7:58", "8:05", "8:08")]
    day = [
        {"line": line, "direction": WAY, "stops": [0, 1, 2, 3, 4], "trips": [local]},
        {"line": line, "direction": WAY, "stops": [0, 3, 4], "trips": [express]},
    ]
    return TripsData.from_artifact(
        {"kind": "trips-server", "version": 1, "built_on": "2026-11-02",
         "stations": STATIONS, "day_types": {"1": day}}
    )  # fmt: skip


def measured(line: str = LINE, first_hop: int = 120) -> MeasuredData:
    code = direction_code(line, WAY)
    hops = {f"{line}|{code}|s{a}|s{b}|0": 120 for a, b in zip("가나다라", "나다라마", strict=True)}
    hops[f"{line}|{code}|s가|s나|0"] = first_hop
    return MeasuredData.from_artifacts(
        {"kind": "b1-server", "version": 1, "as_of": "2026-11-02",
         "stations": {f"{line}|s{s}": {"station_id": s, "name": s} for s in "가나다라마"}},
        {"kind": "b2-server", "version": 1, "hops": hops},
    )  # fmt: skip


def row(no="101", *, sec=240, at="나", made=30, exact=False, express=False) -> Train:
    """도착 API 한 줄. `at`에 있고, 문구로 `sec`초가 남았고, `made`초 전에 만들었다."""
    return Train(
        destination="마", remaining_sec=sec, message="", is_last=False, is_express=express,
        train_no=no, current_station=at, basis="realtime" if exact else "position", exact=exact,
        made_at=NOW - timedelta(seconds=made),
    )  # fmt: skip


def seen(station: str, status=1, ago=30, *, no="101", now=NOW, line=LINE) -> TrainPosition:
    at = now - timedelta(seconds=ago)
    return TrainPosition(line, WAY, no, station, status, at, "마", no == "901", at)


def fix(
    train: Train, station: str, pos=None, *, source=0, now=NOW, line=LINE, first_hop=120
) -> Train | None:
    return corrected(
        train, station, line, WAY, train.current_station, pos,
        trips=trips(source, line), measured=measured(line, first_hop), now=now,
    )  # fmt: skip


@pytest.mark.parametrize(("source", "basis"), [(0, "timetable"), (1, "measured")])
def test_without_a_position_the_same_train_in_the_timetable_answers(source, basis):
    train = fix(row(sec=240), "라", source=source)
    assert (train.remaining_sec, train.basis) == (6 * 60, basis)


def test_a_late_train_still_needs_the_time_from_its_next_stop():
    """7:54에 "나"에 닿았어야 할 열차가 아직 "가"에 있으면, 적어도 나 → 라의 12분이 남았다."""
    assert fix(row(at="가"), "라").remaining_sec == 12 * 60


def test_a_late_train_whose_place_is_unknown_keeps_the_estimate():
    assert fix(row(at=None), "나") == row(at=None)


def test_train_missing_from_the_timetable_keeps_the_estimate():
    assert fix(row("777"), "라") == row("777")


def test_the_same_number_hours_away_is_another_run():
    """운행일이 바뀌는 01시 무렵에는 같은 번호의 다음 날 운행이 잡힌다."""
    assert fix(row(), "라", now=NOW.replace(hour=5)) == row()


@pytest.mark.parametrize(
    ("pos", "left_sec"),
    [
        (seen("가", ago=0), 360),  # 구간마다 평소 120초
        (seen("가", status=0, ago=0), 380),  # 시간표보다 늦으면 늦은 대로
        (seen("나"), 330),  # 셈은 210초지만 시간표(360초 뒤)보다 30초 넘게 이르지는 않다
    ],
)
def test_position_answers_but_not_earlier_than_the_official_timetable(pos, left_sec):
    train = fix(row(), "라", pos)
    assert (train.remaining_sec, train.basis) == (left_sec, "position")


def test_a_line_that_runs_ahead_of_its_timetable_is_not_held_to_it():
    """9호선은 휴일에 절반이 시간표보다 60초 넘게 이르게 온다(2026-12-20)."""
    assert fix(row(), "라", seen("나", line="9호선"), line="9호선").remaining_sec == 210


@pytest.mark.parametrize(
    ("pos", "left_sec"),
    [
        (seen("나"), 12 * 60 - 30),  # 나 도착 7:54 → 라 도착 8:06
        (seen("나", status=2), 11 * 60),  # 나 출발 7:54:30 → 라 도착 8:06, 30초 전에 떠났다
    ],
)
def test_measured_timetable_tells_how_long_that_train_takes(pos, left_sec):
    """도중에 오래 서는 열차를 구간마다 평소 시간(120초)으로 셈하면 몇 분씩 이르다."""
    train = fix(row(), "라", pos, source=1)
    assert (train.remaining_sec, train.basis) == (left_sec, "position")


def test_train_standing_at_its_first_station_leaves_on_time():
    now = NOW.replace(hour=7, minute=45)
    pos = seen("가", ago=240, now=now)
    assert fix(row(at="가"), "라", pos, source=1, now=now).remaining_sec == 21 * 60


def test_train_still_at_its_first_station_after_the_service_day_ends():
    """운행일은 01시에 바뀐다. 전날 막차가 아직 첫 역에 있으면 다음 날 저녁 열차로 셈했다."""
    late = ["K101", False, "마", 1, False, times("24:51", "24:55", "25:01", "25:07", "25:11")]
    day = [{"line": LINE, "direction": WAY, "stops": [0, 1, 2, 3, 4], "trips": [late]}]
    table = TripsData.from_artifact(
        {"kind": "trips-server", "version": 1, "built_on": "2026-11-02",
         "stations": STATIONS, "day_types": {"1": day}}
    )  # fmt: skip
    now = NOW.replace(hour=1, minute=0, second=10)
    got = unlisted(seen("가", now=now), "라", trips=table, measured=measured(), now=now)
    assert got is None or got.remaining_sec < 3600


def test_train_that_left_its_first_station_has_done_its_waiting():
    """구간 시간은 도착부터 잰다. 첫 역에서는 되돌아가려고 서 있던 시간도 든다(9호선 개화)."""
    now = NOW.replace(hour=7, minute=51)
    pos = seen("가", status=2, now=now, line="9호선")
    train = fix(row(at="가"), "나", pos, now=now, line="9호선", first_hop=600)
    assert train.remaining_sec == 3 * 60  # 출발 7:50:30 → 나 도착 7:54


def test_express_without_typical_times_uses_its_own_timetable():
    """급행의 평소 구간 시간은 자주 모자란다. 가 도착 7:58 → 라 도착 8:05."""
    train = fix(row("901", at="가", express=True), "라", seen("가", no="901"))
    assert (train.remaining_sec, train.basis) == (7 * 60 - 30, "position")


def test_exact_seconds_are_kept():
    assert fix(row(exact=True), "라", seen("나")) == row(exact=True)


@pytest.mark.parametrize("exact", [False, True])
def test_express_that_passes_the_station_is_dropped(exact):
    """공항철도 직통이 서지 않는 홍대입구에 다음 열차로 보였다(2026-12-24)."""
    express = row("901", at="가", express=True, exact=exact)
    assert fix(express, "다") is None
    assert fix(express, "라") is not None


def test_station_missing_from_the_timetable_is_not_passed():
    """운행표에 어느 열차도 서지 않는 역(능곡·대곡)은 자료가 없는 것이다."""
    assert fix(row("901", at="가", express=True), "빠진역") is not None


@pytest.mark.parametrize(
    ("pos", "left"),
    [
        (seen("라"), True),  # 다음 역에 있다
        (seen("다", status=2), True),  # 이 역을 떠났다
        (seen("다"), False),
        (seen("나"), False),
    ],
)
def test_train_whose_position_is_past_the_station_is_dropped(pos, left):
    assert (fix(row(sec=0, at="다"), "다", pos) is None) == left


@pytest.mark.parametrize(("at", "here", "gone"), [("라", "나", False), ("다", "나", True)])
def test_loop_train_near_its_end_comes_again(at, here, gone):
    """2호선 본선은 성수에서 번호만 바꾸고 계속 달린다. 끝 무렵의 열차가 앞쪽 역의 다음 열차다.

    이 역을 막 지난 열차는 아니다.
    """
    lap = ["2260", False, "가", 0, False, times("7:00", "7:04", "7:30", "7:58", "8:02")]
    day = [{"line": "2호선", "direction": "내선", "stops": [0, 1, 2, 3, 0], "trips": [lap]}]
    loop = TripsData.from_artifact(
        {"kind": "trips-server", "version": 1, "built_on": "2026-11-02",
         "stations": STATIONS, "day_types": {"1": day}}
    )  # fmt: skip
    pos = TrainPosition("2호선", "내선", "2260", at, 1, NOW, "가", False, NOW)
    train = row("2260", at="라", exact=True)
    got = corrected(
        train, here, "2호선", "내선", "라", pos,
        trips=loop, measured=measured(), now=NOW, keep_seconds=False,
    )  # fmt: skip
    assert got == (None if gone else train)


@pytest.mark.parametrize(("ago", "left"), [(100, False), (130, True)])
def test_train_that_came_over_two_minutes_ago_has_left(ago, left):
    assert (fix(row("777", sec=0, at="나", made=ago), "나") is None) == left
    assert (fix(row(sec=0, at="나"), "나", seen("나", ago=ago)) is None) == left


def test_train_waiting_for_its_departure_time_is_kept():
    """8:06:30에 떠날 열차가 미리 와 있다."""
    assert fix(row(sec=0, at="라", made=400), "라") is not None


def find(pos: TrainPosition, station: str) -> Train | None:
    return unlisted(pos, station, trips=trips(), measured=measured(), now=NOW)


def test_train_only_the_positions_know_is_answered():
    """도착 API는 방향마다 몇 대만 주고 그 사이의 열차를 빠뜨린다(2026-12-24 시청 1호선 상행)."""
    train = find(seen("가", ago=0), "라")
    assert (train.train_no, train.destination, train.basis) == ("101", "마", "position")
    assert (train.remaining_sec, train.message) == (360, "08:06 도착 예정")
    assert (train.is_express, train.is_last) == (False, False)


def test_last_train_only_the_positions_know_keeps_its_mark():
    assert find(replace(seen("가"), last=True), "라").is_last


@pytest.mark.parametrize(
    ("pos", "station"),
    [
        (seen("가", no="901"), "다"),  # 서지 않는 급행
        (seen("가", no="777"), "라"),  # 운행표에 없는 번호
        (seen("라"), "다"),  # 이미 지나갔다
        (seen("나", ago=130), "나"),  # 와서 2분 넘게 있었고 떠날 시각도 지났다
        (seen("가", ago=301), "라"),  # 5분 넘게 지난 위치
    ],
)
def test_position_that_cannot_be_trusted_adds_no_train(pos, station):
    assert find(pos, station) is None


@pytest.mark.parametrize(
    ("minute", "waiting"),
    [
        (45, True),
        (51, True),  # 7:50:30에 떠났다. 위치에는 조금 늦게 나타난다
        (52, False),
    ],
)
def test_train_is_yet_to_leave_until_its_first_departure(minute, waiting):
    now = NOW.replace(hour=7, minute=minute)
    assert yet_to_leave(LINE, WAY, "K101", trips=trips(), now=now) == waiting


def test_unknown_train_is_not_called_yet_to_leave():
    assert not yet_to_leave(LINE, WAY, "777", trips=trips(), now=NOW)
