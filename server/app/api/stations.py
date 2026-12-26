from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.params import MAX_NAME_LENGTH, Name, StationId, parse_time
from app.core.clock import now_kst
from app.core.container import AppServices, get_services
from app.core.errors import InvalidRequest
from app.models.schemas import (
    ArrivalsResponse,
    NearestResponse,
    NearestStation,
    StationItem,
    StationSearchResponse,
    TimetableResponse,
)
from app.services.follow import Follow
from app.services.normalize import normalize_line

router = APIRouter()

MAX_LIMIT = 50
MAX_REACH_SEC = 5400  # 통학 알림: 걷기(최대 30분)와 여유를 더해도 넉넉하다
MAX_TIMETABLE_COUNT = 10


@router.get("/v1/stations/search", response_model=StationSearchResponse)
async def search_stations(
    services: Annotated[AppServices, Depends(get_services)],
    q: str = "",
    limit: int = 20,
) -> StationSearchResponse:
    """역 이름·초성 검색(스펙 6.2, 6.5). 역 데이터는 서버에 있어 외부 API를 부르지 않는다."""
    query = q.strip()
    if not 1 <= len(query) <= MAX_NAME_LENGTH or not 1 <= limit <= MAX_LIMIT:
        raise InvalidRequest("PARAMS")
    return StationSearchResponse(
        items=[
            StationItem(id=s.id, name=s.name, lines=list(s.lines), lat=s.lat, lng=s.lng)
            for s in services.stations.search(query, limit)
        ]
    )


@router.get("/v1/stations/nearest", response_model=NearestResponse)
async def nearest_station(
    services: Annotated[AppServices, Depends(get_services)],
    lat: float | None = None,
    lng: float | None = None,
) -> NearestResponse:
    """현재 위치에서 반경 2km 안의 가장 가까운 역(재설계 스펙 6). 외부 호출은 없다."""
    if lat is None or lng is None or not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise InvalidRequest("PARAMS")
    found = services.stations.nearest(lat, lng)
    if found is None:
        return NearestResponse(station=None)
    station, distance_m = found
    return NearestResponse(
        station=NearestStation(id=station.id, name=station.name, distance_m=distance_m)
    )


@router.get("/v1/stations/{station_id}/arrivals", response_model=ArrivalsResponse)
async def station_arrivals(
    station_id: StationId,
    request: Request,
    services: Annotated[AppServices, Depends(get_services)],
    line: Name | None = None,
    towards: Name | None = None,
    at: str | None = None,
    reach_sec: Annotated[int | None, Query(alias="reachSec", ge=0, le=MAX_REACH_SEC)] = None,
    train_no: Annotated[str | None, Query(alias="trainNo", max_length=MAX_NAME_LENGTH)] = None,
    departs_at: Annotated[str | None, Query(alias="departsAt")] = None,
    live_no: Annotated[str | None, Query(alias="liveNo", max_length=MAX_NAME_LENGTH)] = None,
    expected_at: Annotated[str | None, Query(alias="expectedAt")] = None,
) -> ArrivalsResponse:
    """호선·방향별 다음 열차 2대(스펙 6.2)와, 갈라지는 방향이면 빠진 행선지의 첫 열차.

    서울시 응답은 20초 동안 캐시한다.

    `at`(ISO 시각)을 주면 그 시각 이후 열차다(설계 2026-11-22).
    60분 안은 실시간·열차 위치 계산, 그 밖은 시간표.
    `reachSec`(통학 알림)을 주면 그만큼 뒤에 오는 열차가 나올 때까지 시간표로 잇는다.
    `departsAt`(고른 출발 시각)과 `trainNo`를 주면 그 열차가 언제 오는지 `chosen`으로 답한다.
    다음 조회에는 지난 답의 `liveNo`와 도착 시각(`expectedAt`)을 함께 보낸다.
    """
    departs, expected = parse_time(departs_at), parse_time(expected_at)
    follow = Follow(train_no, departs, live_no, expected) if departs else None
    response, cache_status = await services.arrivals.get_arrivals(
        station_id, line, towards, at=parse_time(at), reach_sec=reach_sec, follow=follow
    )
    request.state.cache_status = cache_status
    return response


@router.get("/v1/stations/{station_id}/timetable", response_model=TimetableResponse)
async def station_timetable(
    station_id: StationId,
    services: Annotated[AppServices, Depends(get_services)],
    line: Name,
    direction: Name,
    from_: Annotated[str | None, Query(alias="from")] = None,
    count: int = 4,
) -> TimetableResponse:
    """`from` 이후 시간표 열차 `count`대(기본 4, 최대 10). 재설계 스펙 6.

    갈라지는 방향이면 빠진 행선지의 첫 열차를 뒤에 더한다.
    """
    if not 1 <= count <= MAX_TIMETABLE_COUNT:
        raise InvalidRequest("PARAMS")
    after = parse_time(from_) or now_kst(services.clock)
    trains = services.timetable.trains(station_id, line, direction, after, count)
    if station := services.stations.get(station_id):
        way = (station, normalize_line(line), direction)
        trains = trains + services.arrivals.every_branch.extra_departures(*way, trains)
    return TimetableResponse(
        station_id=station_id,
        line=normalize_line(line),
        direction=direction,
        trains=trains,
        source=trains[0].source if trains else "none",
    )
