from fastapi import APIRouter

router = APIRouter()


@router.get("/health")
def mobile_health() -> dict[str, str]:
    return {"status": "ok"}
