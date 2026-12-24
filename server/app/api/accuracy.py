from typing import Annotated

from fastapi import APIRouter, Depends

from app.core.container import AppServices, get_services
from app.models.schemas import AccuracyResponse

router = APIRouter()


@router.get("/v1/accuracy", response_model=AccuracyResponse)
async def accuracy(
    services: Annotated[AppServices, Depends(get_services)],
) -> AccuracyResponse:
    """운행표로 안내한 도착이 실제와 얼마나 맞았나(최근 28일, 노선별).

    VM이 밤마다 전날을 채점한다(ml/accuracy.py). 아직 받지 못했으면 days가 0이다.
    """
    return services.measured.current_accuracy() or AccuracyResponse(
        days=0, date_from=None, date_to=None, total=None, lines=[]
    )
