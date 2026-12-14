"""
The backup folder, with the same files the Node service writes, so either can read the other's:

    2026-12-09T23-50-00-000Z.json.gz   one per backup: {"version": 1, "revision": …, "data": …}
    images/<id>.<type>                 each photo once, shared by all the backups that use it
"""

import gzip
import json
import os
import re
from pathlib import Path
from typing import Any

SUFFIX = ".json.gz"
PART = ".part"
# Colons are not allowed in every file system.
FILE = re.compile(r"(\d{4}-\d\d-\d\d)T(\d\d)-(\d\d)-(\d\d)-(\d{3})Z\.json\.gz", re.ASCII)
# Node's default level, so the files come out alike.
COMPRESS_LEVEL = 6


def is_backup_id(backup_id: str) -> bool:
    return FILE.fullmatch(backup_id + SUFFIX) is not None


def write_safely(path: Path, content: bytes) -> None:
    """Writes it under another name first, so it is never left halfway, and only for its owner."""
    part = path.with_name(path.name + PART)
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "wb") as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())
    part.replace(path)


class BackupFolder:
    """Plain file work; the service runs it in a thread, so the API keeps answering meanwhile."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.images = path / "images"

    def prepare(self) -> None:
        self.images.mkdir(mode=0o700, parents=True, exist_ok=True)

    def is_ready(self) -> bool:
        return self.path.is_dir()

    def ids(self) -> list[str]:
        """From newest to oldest."""
        names = (name for name in os.listdir(self.path) if FILE.fullmatch(name))
        return sorted((name.removesuffix(SUFFIX) for name in names), reverse=True)

    def read(self, backup_id: str) -> dict[str, Any]:
        content = (self.path / f"{backup_id}{SUFFIX}").read_bytes()
        return json.loads(gzip.decompress(content))

    def write(self, backup_id: str, content: str) -> None:
        compressed = gzip.compress(content.encode(), compresslevel=COMPRESS_LEVEL)
        write_safely(self.path / f"{backup_id}{SUFFIX}", compressed)

    def delete(self, backup_id: str) -> None:
        (self.path / f"{backup_id}{SUFFIX}").unlink()

    def image_files(self) -> dict[str, str]:
        """The file of each image, by id; the extension is its type."""
        names = (name for name in os.listdir(self.images) if not name.endswith(PART))
        return {name.split(".")[0]: name for name in names}

    def read_image(self, name: str) -> bytes:
        return (self.images / name).read_bytes()

    def write_image(self, name: str, data: bytes) -> None:
        write_safely(self.images / name, data)

    def delete_image(self, name: str) -> None:
        (self.images / name).unlink()
