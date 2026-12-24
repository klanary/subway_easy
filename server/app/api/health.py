import os

from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    commit = os.environ.get("RENDER_GIT_COMMIT")  # Render에서만 있다
    return {"status": "ok", "commit": commit} if commit else {"status": "ok"}
