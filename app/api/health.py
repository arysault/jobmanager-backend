"""Root health probes (unversioned, outside /api/v1). See docs/adr/0002-health-probes.md."""

from fastapi import APIRouter, status

from app.api.deps import HealthServiceDep
from app.core.exceptions import ErrorResponse
from app.schemas.health import HealthRead, LivenessRead

router = APIRouter(tags=["health"])


@router.get(
    "/health/live",
    response_model=LivenessRead,
    status_code=status.HTTP_200_OK,
    responses={500: {"model": ErrorResponse}},
)
async def get_liveness() -> LivenessRead:
    """Liveness: the process is up. No dependencies, no I/O."""
    return LivenessRead(status="ok")


@router.get(
    "/health/ready",
    response_model=HealthRead,
    status_code=status.HTTP_200_OK,
    responses={
        500: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def get_readiness(service: HealthServiceDep) -> HealthRead:
    """Readiness: the database is reachable, so the instance can serve traffic."""
    return await service.check()
