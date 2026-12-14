from fastapi import APIRouter, Response

from app.api.dependencies import Service
from app.schemas.responses import ServiceStatus

router = APIRouter(tags=["status"])


@router.get("/health")
def health() -> ServiceStatus:
    return ServiceStatus(status="ok")


@router.get("/ready", responses={503: {"model": ServiceStatus}})
def ready(service: Service, response: Response) -> ServiceStatus:
    if service.cache.ready():
        return ServiceStatus(status="ready")
    response.status_code = 503
    return ServiceStatus(status="not_ready")
