"""`/api/backups` and `/api/restore`: the same routes the Ilusia app has always called."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import get_backup_service
from app.api.schemas import Backup, BackupList, Created, ErrorMessage, Restored, RestoreRequest
from app.services.backups import BackupService

router = APIRouter(prefix="/api", tags=["backups"])

Service = Annotated[BackupService, Depends(get_backup_service)]
UNAVAILABLE = {"model": ErrorMessage, "description": "The database or the folder failed."}


@router.get("/backups", responses={503: UNAVAILABLE})
async def list_backups(service: Service) -> BackupList:
    """The backups in the folder, from newest to oldest."""
    found = await service.list()
    backups = [
        Backup(id=b.id, date=b.date, products=b.products, sales=b.sales, customers=b.customers)
        for b in found.backups
    ]
    return BackupList(folder=found.folder, failed=found.failed, backups=backups)


@router.post("/backups", responses={503: UNAVAILABLE})
async def create_backup(service: Service) -> Created:
    """Makes a backup now, unless nothing changed since the last one."""
    return Created(created=await service.create())


@router.post(
    "/restore",
    responses={
        400: {"model": ErrorMessage, "description": "There is no backup with that id."},
        409: {"model": ErrorMessage, "description": "The app kept saving at the same time."},
        503: UNAVAILABLE,
    },
)
async def restore_backup(request: RestoreRequest, service: Service) -> Restored:
    """
    Leaves the data as it was in that backup. What there was before is backed up first, so it can
    be undone.
    """
    return Restored(revision=await service.restore(request.id))
