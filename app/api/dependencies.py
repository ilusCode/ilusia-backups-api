from fastapi import Request

from app.services.backups import BackupService


def get_backup_service(request: Request) -> BackupService:
    """The service created when the API started."""
    return request.app.state.backups
