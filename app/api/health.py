from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_backup_service
from app.api.schemas import ErrorMessage, Health
from app.services.backups import BackupService

router = APIRouter(tags=["health"])


@router.get("/health", responses={503: {"model": ErrorMessage}})
async def health(service: Annotated[BackupService, Depends(get_backup_service)]) -> Health:
    """Whether the API can reach the database and the folder; the container's health check."""
    await service.check()
    return Health(status="ok")
