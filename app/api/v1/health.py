from fastapi import APIRouter, status

from app.api.v1.deps import HealthServiceDep
from app.core.exceptions import ErrorResponse
from app.schemas.health import HealthRead

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthRead,
    status_code=status.HTTP_200_OK,
    responses={
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_health(service: HealthServiceDep) -> HealthRead:
    return await service.check()
