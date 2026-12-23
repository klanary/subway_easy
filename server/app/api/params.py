from datetime import datetime

from app.core.clock import KST
from app.core.errors import InvalidRequest

# 이 밖의 날짜는 앞뒤 하루를 계산하다 넘칠 수 있고, 열차 시각을 물을 일도 없다
YEARS = range(2000, 2101)


def parse_time(value: str | None) -> datetime | None:
    """ISO 시각. 생략하면 None, 시간대가 없으면 한국 시간으로 본다. 형식이 틀리면 400(PARAMS)."""
    if value is None:
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError as e:
        raise InvalidRequest("PARAMS") from e
    if at.year not in YEARS:
        raise InvalidRequest("PARAMS")
    return at if at.tzinfo else at.replace(tzinfo=KST)
