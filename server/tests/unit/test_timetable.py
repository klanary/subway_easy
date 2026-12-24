"""운행일·요일 구분과 서울시 시간표 줄의 규칙(재설계 스펙 5.2)."""

from datetime import date, datetime

from app.core.clock import KST
from app.services.timetable import is_express_row, is_stray_row, service_days, week_tag

AFTER_8 = datetime(2026, 11, 13, 8, 0, tzinfo=KST)


def test_week_tag():
    assert [week_tag(date(2026, 11, d)) for d in (13, 14, 15)] == [1, 2, 3]  # 금·토·일
    assert week_tag(date(2026, 12, 25)) == 3  # 성탄절(금)
    assert week_tag(date(2026, 3, 2)) == 3  # 삼일절 대체공휴일(월)


def test_after_midnight_uses_previous_service_day():
    days = service_days(datetime(2026, 11, 14, 0, 30, tzinfo=KST))  # 토요일 새벽
    assert days == [(date(2026, 11, 13), 1), (date(2026, 11, 14), 2)]


def test_daytime_uses_today_only():
    assert service_days(AFTER_8) == [(date(2026, 11, 13), 1)]


def test_line_4_express_is_known_by_its_train_number():
    # 공식 시간표는 4호선 급행도 일반(G)으로 준다. 평일 일곱 대(K4401~K4408)만 역을 건너뛴다.
    # 1호선에도 K44로 시작하는 번호가 있지만 그쪽은 표시가 맞게 온다.
    def express(line, train_no, flag="G"):
        return is_express_row(line, {"TRAIN_NO": train_no, "EXPRESS_YN": flag})

    assert express("4호선", "K4408") is True
    assert express("4호선", "K4310") is False
    assert express("1호선", "K4408") is False
    assert express("9호선", "9501", flag="D") is True


def test_stray_row_at_a_station_before_the_origin_is_not_a_train():
    # 안산(1759)에서 07:32:30에 떠나는 K4310이 오이도(1762) 시간표에 24:00:00 출발로 들어 있다.
    stray = {"ARRIVETIME": "00:00:00", "LEFTTIME": "24:00:00", "TRAIN_NO": "K4310"}
    assert is_stray_row("1762", {**stray, "ORIGINSTATION": "1759"})
    # 정말 이 역에서 자정에 떠나는 열차는 남는다
    assert not is_stray_row("1762", {**stray, "ORIGINSTATION": "1762"})
