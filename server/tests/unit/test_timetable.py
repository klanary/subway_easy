"""서울시 시간표 해석(재설계 스펙 5.2).

영등포구청 5호선 평일 상행 샘플은 2026-11-12에 받은 실제 응답이다.
"""

from datetime import date, datetime

import pytest

from app.core.clock import KST
from app.services.timetable import departures, parse_hms, service_days, week_tag
from tests.helpers import load_fixture

AFTER_8 = datetime(2026, 11, 13, 8, 0, tzinfo=KST)


@pytest.fixture
def real_rows() -> list[dict]:
    _, body = load_fixture("seoul_timetable_yeongdeungpo_weekday_up.json")
    return body["SearchSTNTimeTableByIDService"]["row"]


def test_week_tag():
    assert [week_tag(date(2026, 11, d)) for d in (13, 14, 15)] == [1, 2, 3]  # 금·토·일
    assert week_tag(date(2026, 12, 25)) == 3  # 성탄절(금)
    assert week_tag(date(2026, 3, 2)) == 3  # 삼일절 대체공휴일(월)


def test_parse_past_midnight():
    assert parse_hms("25:00:00", date(2026, 11, 13)) == datetime(2026, 11, 14, 1, 0, tzinfo=KST)
    assert parse_hms("05:35:30", date(2026, 11, 13)) == datetime(
        2026, 11, 13, 5, 35, 30, tzinfo=KST
    )
    assert parse_hms("bad", date(2026, 11, 13)) is None


def test_after_midnight_uses_previous_service_day():
    days = service_days(datetime(2026, 11, 14, 0, 30, tzinfo=KST))  # 토요일 새벽
    assert days == [(date(2026, 11, 13), 1), (date(2026, 11, 14), 2)]


def test_daytime_uses_today_only():
    assert service_days(AFTER_8) == [(date(2026, 11, 13), 1)]


def test_departures_sorted_after_time(real_rows):
    trains = departures(real_rows, "2524", date(2026, 11, 13), AFTER_8, 4, line="5호선")
    assert len(trains) == 4
    assert [t.departs_at for t in trains] == sorted(t.departs_at for t in trains)
    assert all(t.departs_at >= AFTER_8 for t in trains)
    assert trains[0].destination == "방화" and trains[0].train_no


def test_departures_after_midnight_from_previous_day(real_rows):
    after = datetime(2026, 11, 14, 0, 10, tzinfo=KST)
    trains = departures(real_rows, "2524", date(2026, 11, 13), after, 4, line="5호선")
    assert trains and trains[0].departs_at.day == 14 and trains[0].departs_at.hour == 0


def test_departures_skip_terminating(real_rows):
    rows = [{**real_rows[0], "DESTSTATION": "2524"}, {**real_rows[1], "LEFTTIME": "00:00:00"}]
    assert (
        departures(
            rows,
            "2524",
            date(2026, 11, 13),
            datetime(2026, 11, 13, 0, 0, tzinfo=KST),
            4,
            line="5호선",
        )
        == []
    )


def test_express_flag(real_rows):
    rows = [{**real_rows[0], "EXPRESS_YN": "D"}, {**real_rows[1], "EXPRESS_YN": "G"}]
    trains = departures(
        rows, "2524", date(2026, 11, 13), datetime(2026, 11, 13, 0, 0, tzinfo=KST), 4, line="5호선"
    )
    assert [t.is_express for t in trains] == [True, False]


def test_loop_train_that_starts_here_is_not_a_terminating_train(real_rows):
    # 2호선 성수: 떠나는 열차도 한 바퀴를 돌아 성수에서 끝난다(출발역 = 도착역, 2026-12-22).
    base = {**real_rows[0], "DESTSTATION": "0211", "LEFTTIME": "08:10:00"}
    rows = [
        {**base, "ORIGINSTATION": "0211", "TRAIN_NO": "2101"},
        {**base, "ORIGINSTATION": "0219", "TRAIN_NO": "2001"},
    ]
    trains = departures(rows, "0211", date(2026, 11, 13), AFTER_8, 4, line="2호선")
    assert [t.train_no for t in trains] == ["2101"]


def test_line_4_express_is_known_by_its_train_number():
    # 공식 시간표는 4호선 급행도 일반(G)으로 준다. 평일 일곱 대(K4401~K4408)만 역을 건너뛴다.
    # 1호선에도 K44로 시작하는 번호가 있지만 그쪽은 표시가 맞게 온다.
    def express(line, train_no, flag="G"):
        row = {"LEFTTIME": "08:10:00", "TRAIN_NO": train_no, "EXPRESS_YN": flag}
        (train,) = departures([row], "0433", date(2026, 11, 13), AFTER_8, 1, line=line)
        return train.is_express

    assert express("4호선", "K4408") is True
    assert express("4호선", "K4310") is False
    assert express("1호선", "K4408") is False
    assert express("9호선", "9501", flag="D") is True


def test_stray_row_at_a_station_before_the_origin_is_not_a_train():
    # 안산(1759)에서 07:32:30에 떠나는 K4310이 오이도(1762) 시간표에 24:00:00 출발로 들어 있다.
    stray = {"ARRIVETIME": "00:00:00", "LEFTTIME": "24:00:00", "TRAIN_NO": "K4310"}
    night = datetime(2026, 11, 13, 23, 50, tzinfo=KST)

    def trains(origin):
        rows = [{**stray, "ORIGINSTATION": origin}]
        return departures(rows, "1762", date(2026, 11, 13), night, 4, line="4호선")

    assert trains("1759") == []
    assert len(trains("1762")) == 1  # 정말 이 역에서 자정에 떠나는 열차는 남는다
