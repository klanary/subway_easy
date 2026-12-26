"""운행일·요일 구분과 서울시 시간표 줄의 규칙. 외부 호출 없는 순수 함수만 둔다."""

from datetime import date, datetime, timedelta

import holidays

from app.core.clock import KST

WEEKDAY, SATURDAY, HOLIDAY = 1, 2, 3
# 자정 넘어 다니는 열차("24:30:00")는 전날 시간표에 있다. 이 시각 전에는 전날 시간표도 본다.
SERVICE_DAY_START_HOUR = 5
EXPRESS_FLAGS = frozenset({"D"})  # 시간표 EXPRESS_YN: G 일반, D 급행(2026-11-12 9호선 확인)

_KR_HOLIDAYS = holidays.country_holidays("KR")
# 공식 시간표는 4호선 급행도 G로 준다. 평일 K4401~K4408 일곱 대만 여섯 역을 건너뛰므로(2026-12-23
# 전체 운행에서 확인) 번호로 가린다. 1호선에도 K44로 시작하는 번호가 있어 호선을 함께 본다.
EXPRESS_TRAIN_PREFIX = {"4호선": "K44"}

# 서울시 시간표 API가 데이터를 주는 노선(2026-11-17 확인). 그 밖은 실측 시간표로 채운다.
OFFICIAL_LINES = frozenset(f"{n}호선" for n in range(1, 10))


def is_express_row(line: str, row: dict) -> bool:
    """시간표 한 줄이 급행인가."""
    prefix = EXPRESS_TRAIN_PREFIX.get(line)
    return row.get("EXPRESS_YN") in EXPRESS_FLAGS or (
        prefix is not None and str(row.get("TRAIN_NO") or "").startswith(prefix)
    )


def is_passed_row(line: str, station_cd: str, row: dict) -> bool:
    """급행이 서지 않고 지나가는 역의 줄인가.

    1호선 급행은 지나가는 역에도 줄이 있다. 도착은 비어 있고(00:00:00) 출발에 지나가는 시각이 있다.
    도착이 비는 것은 시작역도 같아 함께 본다. 2026-12-26 1호선 평일·휴일 시간표에서 이런 줄이
    4,923개였고, 12월 14~25일 기록에서 급행이 그 역에 선 것은 0.3%였다.
    """
    return (
        is_express_row(line, row)
        and row.get("ARRIVETIME") == "00:00:00"
        and row.get("ORIGINSTATION") not in (None, "", station_cd)
    )


def is_stray_row(station_cd: str, row: dict) -> bool:
    """그 열차가 서지 않는 역에 잘못 들어온 줄인가.

    안산에서 아침에 떠나는 4호선 K4310이 그 앞 오이도에 "24:00:00" 출발로 들어 있다. 시작역이
    아닌데 도착 시각이 없는 줄은 많지만, 출발이 꼭 24:00:00인 것은 이 한 줄뿐이다(2026-12-23).
    """
    return (
        row.get("LEFTTIME") == "24:00:00"
        and row.get("ARRIVETIME") == "00:00:00"
        and row.get("ORIGINSTATION") not in (None, "", station_cd)
    )


def week_tag(day: date) -> int:
    """공휴일(대체공휴일·선거일 포함)·일요일 3, 토요일 2, 그 밖 1."""
    if day in _KR_HOLIDAYS or day.weekday() == 6:
        return HOLIDAY
    return SATURDAY if day.weekday() == 5 else WEEKDAY


def service_days(at: datetime) -> list[tuple[date, int]]:
    """`at` 이후 열차를 찾을 때 볼 시간표 날짜와 요일 코드. 새벽이면 전날도 본다."""
    local = at.astimezone(KST)
    today = local.date()
    days = [(today, week_tag(today))]
    if local.hour < SERVICE_DAY_START_HOUR:
        yesterday = today - timedelta(days=1)
        days.insert(0, (yesterday, week_tag(yesterday)))
    return days
