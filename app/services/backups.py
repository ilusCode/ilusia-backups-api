"""
The backup rules, the same as the Node service's (ilusia_sales_manager/server/backups.mjs): a backup
only when something changed, the photos saved once, and which backups to keep.
"""

import asyncio
import contextlib
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from typing import Any

from app.core.jsonjs import dumps
from app.repositories.database import Database
from app.repositories.folder import FILE, SUFFIX, BackupFolder, is_backup_id

logger = logging.getLogger("ilusia_backups_api")

# Also keeps anything in an id from being taken as a path.
IMAGE_ID = re.compile(r"[\w-]+", re.ASCII)
VERSION = 1


class MissingBackupError(ValueError):
    """There is no backup with that id."""


@dataclass(frozen=True)
class Summary:
    """What the list shows of a backup, read once: a backup never changes."""

    id: str
    date: str
    revision: int
    products: int
    sales: int
    customers: int
    images: tuple[str, ...]


@dataclass(frozen=True)
class BackupList:
    folder: str
    failed: bool
    backups: list[Summary]


def date_of(backup_id: str) -> datetime:
    match = FILE.fullmatch(backup_id + SUFFIX)
    if match is None:
        raise MissingBackupError("The backup does not exist.")
    day, hours, minutes, seconds, milliseconds = match.groups()
    moment = datetime.fromisoformat(f"{day}T{hours}:{minutes}:{seconds}.{milliseconds}")
    return moment.replace(tzinfo=UTC)


def new_id(now: datetime) -> str:
    """`2026-12-09T23-50-00-000Z`, the time in UTC, as the Node service names them."""
    moment = now.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H-%M-%S-") + f"{moment.microsecond // 1000:03d}Z"


def iso_date(backup_id: str) -> str:
    moment = date_of(backup_id)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def ids_to_keep(ids: Iterable[str], zone: tzinfo | None = None) -> list[str]:
    """
    The newest 20, the last one of each of the 30 most recent days, and the last one of each of the
    12 most recent months. Counts only the days that have backups, so time alone deletes none.
    """
    newest = sorted(ids, reverse=True)

    def day(backup_id: str) -> str:
        return date_of(backup_id).astimezone(zone).strftime("%Y-%m-%d")

    def last_of_each(period: Callable[[str], str], limit: int) -> list[str]:
        last: dict[str, str] = {}
        for backup_id in newest:
            last.setdefault(period(backup_id), backup_id)
        return list(last.values())[:limit]

    kept = [
        *newest[:20],
        *last_of_each(day, 30),
        *last_of_each(lambda backup_id: day(backup_id)[:7], 12),
    ]
    return list(dict.fromkeys(kept))


def image_ids(data: dict[str, Any]) -> list[str]:
    """The photos a backup's products use."""
    return [
        file_id
        for image in data.get("images") or []
        for file_id in image.get("files") or []
        if isinstance(file_id, str) and IMAGE_ID.fullmatch(file_id)
    ]


class BackupService:
    def __init__(
        self,
        database: Database,
        folder: BackupFolder,
        label: str | None = None,
        zone: tzinfo | None = None,
    ) -> None:
        self._database = database
        self._folder = folder
        self._label = label or str(folder.path)
        self._zone = zone
        self._summaries: dict[str, Summary] = {}
        # One at a time, so a backup is never made halfway through a restore.
        self._lock = asyncio.Lock()
        self.failed = False

    async def _summarize(self, backup_id: str) -> Summary:
        if backup_id not in self._summaries:
            content = await asyncio.to_thread(self._folder.read, backup_id)
            data = content["data"]
            self._summaries[backup_id] = Summary(
                id=backup_id,
                date=iso_date(backup_id),
                revision=content["revision"],
                products=len(data["products"]),
                sales=len(data["sales"]),
                customers=len(data["customers"]),
                images=tuple(image_ids(data)),
            )
        return self._summaries[backup_id]

    async def _read_all(self) -> tuple[list[Summary], bool]:
        """From newest to oldest, and whether any is damaged; the damaged ones are left out."""
        await asyncio.to_thread(self._folder.prepare)
        ids = await asyncio.to_thread(self._folder.ids)
        backups = []
        for backup_id in ids:
            try:
                backups.append(await self._summarize(backup_id))
            except (OSError, EOFError, ValueError, KeyError, TypeError) as problem:
                logger.error("Backup %s is damaged: %s", backup_id, type(problem).__name__)
        return backups, len(backups) < len(ids)

    async def _save_images(self, ids: list[str]) -> None:
        saved = await asyncio.to_thread(self._folder.image_files)
        for file_id in dict.fromkeys(ids):
            if file_id in saved:
                continue
            image = await self._database.read_file(file_id)
            if image is not None:
                name = f"{file_id}.{image.content_type.split('/')[1]}"
                await asyncio.to_thread(self._folder.write_image, name, image.data)

    async def _prune(self) -> None:
        backups, damaged = await self._read_all()
        keep = set(ids_to_keep((b.id for b in backups), self._zone))
        for backup in backups:
            if backup.id not in keep:
                await asyncio.to_thread(self._folder.delete, backup.id)
                self._summaries.pop(backup.id, None)
        # There is no way to know which images the damaged ones need.
        if damaged:
            return
        used = {image for b in backups if b.id in keep for image in b.images}
        for file_id, name in (await asyncio.to_thread(self._folder.image_files)).items():
            if file_id not in used:
                await asyncio.to_thread(self._folder.delete_image, name)

    async def _create_now(self) -> bool:
        revision, data = await self._database.dump()
        backups, _ = await self._read_all()
        if backups and backups[0].revision == revision:
            return False
        await self._save_images(image_ids(data))
        backup_id = new_id(datetime.now(UTC))
        # Two in the same millisecond would have the same name.
        while backups and backup_id <= backups[0].id:
            await asyncio.sleep(0.001)
            backup_id = new_id(datetime.now(UTC))
        content = dumps({"version": VERSION, "revision": revision, "data": data})
        await asyncio.to_thread(self._folder.write, backup_id, content)
        # Makes sure it can be read before deleting any other.
        await self._summarize(backup_id)
        await self._prune()
        return True

    async def create(self) -> bool:
        """Makes a backup, unless nothing changed since the last one; returns whether it did."""
        try:
            async with self._lock:
                created = await self._create_now()
        except Exception:
            self.failed = True
            raise
        self.failed = False
        return created

    async def create_quietly(self) -> None:
        try:
            if await self.create():
                logger.info("Backup made.")
        except Exception as problem:
            logger.error("The backup could not be made: %s", type(problem).__name__)

    async def run(self, every_seconds: float, stop: asyncio.Event) -> None:
        """Backs up now and then every so often, until `stop` is set."""
        while not stop.is_set():
            await self.create_quietly()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), every_seconds)

    async def list(self) -> BackupList:
        backups, _ = await self._read_all()
        return BackupList(folder=self._label, failed=self.failed, backups=backups)

    async def restore(self, backup_id: str) -> int:
        """
        Leaves the database as it was in that backup and returns the new revision. Backs up what
        is there first, so it can be undone.
        """
        if not is_backup_id(backup_id):
            raise MissingBackupError("The backup does not exist.")
        async with self._lock:
            backups, _ = await self._read_all()
            if not any(b.id == backup_id for b in backups):
                raise MissingBackupError("The backup does not exist.")
            # Read first, in case it is one of those that are deleted when making the new one.
            data = (await asyncio.to_thread(self._folder.read, backup_id))["data"]
            files = await asyncio.to_thread(self._folder.image_files)
            images = []
            for file_id in image_ids(data):
                name = files.get(file_id)
                if name is not None:
                    content = await asyncio.to_thread(self._folder.read_image, name)
                    images.append((file_id, name.split(".")[1], content))
            await self._create_now()
            for file_id, extension, content in images:
                await self._database.restore_file(file_id, f"image/{extension}", content)
            return await self._database.restore(data)

    async def check(self) -> None:
        """Raises if the database or the folder cannot be used."""
        await self._database.ping()
        if not await asyncio.to_thread(self._folder.is_ready):
            raise FileNotFoundError("The backup folder is not there.")
