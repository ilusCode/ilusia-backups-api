import copy
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app
from app.repositories.database import (
    COLLECTIONS,
    DataChangedError,
    StoredFile,
    restore_changes,
)
from app.repositories.folder import BackupFolder
from app.services.backups import BackupService

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8


def sample_data(**extra: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """The data of a small store, as MongoDB gives it back: with `_id` and `order`."""
    data: dict[str, list[dict[str, Any]]] = {name: [] for name in COLLECTIONS}
    data["products"] = [
        {"_id": "p1", "id": "p1", "name": "Café", "price": 120.0, "order": 100_000.0},
        {"_id": "p2", "id": "p2", "name": "Taza", "price": 85.5, "order": 100_001},
    ]
    data["images"] = [{"_id": "i1", "id": "i1", "files": ["photo-1", "../escape"], "order": 3}]
    data["sales"] = [{"_id": "s1", "id": "s1", "total": 120, "order": 4}]
    data.update(extra)
    return data


class MemoryDatabase:
    """Stands in for MongoDB in the tests; it follows the same rules for restoring."""

    def __init__(self, data: dict[str, list[dict[str, Any]]] | None = None) -> None:
        self.revision = 7
        self.data = data if data is not None else sample_data()
        self.files: dict[str, StoredFile] = {"photo-1": StoredFile("image/png", PNG)}
        self.reachable = True
        self.conflicts = 0
        self.restored: list[dict[str, Any]] = []

    async def dump(self):
        self._check()
        return self.revision, copy.deepcopy(self.data)

    async def restore(self, data):
        self._check()
        if self.conflicts:
            self.conflicts -= 1
            raise DataChangedError("The data changed.")
        self.restored.append(restore_changes(self.data, data))
        for name, documents in data.items():
            if documents is not None:
                self.data[name] = copy.deepcopy(documents)
        self.revision += 1
        return self.revision

    async def read_file(self, file_id):
        self._check()
        return self.files.get(file_id)

    async def restore_file(self, file_id, content_type, data):
        self.files.setdefault(file_id, StoredFile(content_type, data))

    async def ping(self):
        self._check()

    def _check(self):
        if not self.reachable:
            from pymongo.errors import ServerSelectionTimeoutError

            raise ServerSelectionTimeoutError("no server")


# The key the Ilusia service would send; the test clients send it unless a test says otherwise.
KEY = "key-of-the-tests"
KEY_HEADER = {"X-Internal-Key": KEY}


def settings(**values: Any) -> Settings:
    values.setdefault("internal_api_key", KEY)
    return Settings(_env_file=None, _secrets_dir=None, **values)


@pytest.fixture
def database() -> MemoryDatabase:
    return MemoryDatabase()


@pytest.fixture
def folder(tmp_path: Path) -> BackupFolder:
    return BackupFolder(tmp_path / "backups")


@pytest.fixture
def service(database, folder) -> BackupService:
    return BackupService(database, folder)


@pytest.fixture
def client(database, tmp_path):
    app = create_app(settings(backup_folder=tmp_path / "backups", auto_backups=False), database)
    with TestClient(app, base_url="http://127.0.0.1:4320", headers=KEY_HEADER) as test_client:
        yield test_client
