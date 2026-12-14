"""
Ilusia's data in MongoDB, read and written with the same rules as the Node service
(ilusia_sales_manager/server/database.mjs), so both can work on it at the same time.

The `state` document holds the revision, which goes up by one with every save. A save first records
its changes as `pending`, together with the new revision, only if the revision is still the one it
read; then it applies them and removes `pending`. If a save stops halfway, whoever comes next
finishes it: applying the same changes twice leaves the same result.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from bson import Binary
from pymongo import DeleteOne, ReturnDocument, UpdateOne

from app.core.jsonjs import dumps

# The app's collections and the field that identifies each document, in the Node service's order.
COLLECTIONS = {
    "products": "id",
    "categories": "name",
    "sales": "id",
    "customers": "id",
    "discounts": "id",
    "history": "id",
    "images": "id",
    "expenses": "id",
    "cashCuts": "id",
    "purchases": "id",
    "orders": "id",
}
# How many times to read or restore again when the app saves at the same moment.
ATTEMPTS = 5

type Document = dict[str, Any]
type Data = dict[str, list[Document]]
type Changes = dict[str, dict[str, list[Any]]]


class DataChangedError(RuntimeError):
    """The app kept saving changes while this was being done."""


@dataclass(frozen=True)
class StoredFile:
    content_type: str
    data: bytes


class Database(Protocol):
    async def dump(self) -> tuple[int, Data]: ...

    async def restore(self, data: Data) -> int: ...

    async def read_file(self, file_id: str) -> StoredFile | None: ...

    async def restore_file(self, file_id: str, content_type: str, data: bytes) -> None: ...

    async def ping(self) -> None: ...


def restore_changes(current: Data, wanted: dict[str, Any]) -> Changes:
    """
    What to save and delete so the database holds `wanted`, a backup's data. Only the documents
    that are different are saved, with the position they had.
    """
    changes: Changes = {}
    for name in COLLECTIONS:
        documents = wanted.get(name)
        # A backup from before the collection existed says nothing about it.
        if documents is None:
            continue
        now = {document["_id"]: dumps(document) for document in current[name]}
        different = [d for d in documents if now.get(d["_id"]) != dumps(d)]
        keys = {document["_id"] for document in documents}
        changes[name] = {
            "save": [
                {key: value for key, value in d.items() if key not in ("_id", "order")}
                for d in different
            ],
            "remove": [key for key in now if key not in keys],
            "orders": [d.get("order") for d in different],
        }
    return changes


def write_operations(changes: Changes, revision: int) -> dict[str, list[Any]]:
    """The writes for each collection, as the Node service makes them."""
    position = 0
    operations: dict[str, list[Any]] = {}
    for name, change in changes.items():
        orders = change.get("orders") or []
        saves = []
        for index, document in enumerate(change["save"]):
            key = document[COLLECTIONS[name]]
            # `order` keeps the position in which it was added, even if it is updated later.
            added = {"$ifNull": ["$order", revision * 100_000 + position]}
            position += 1
            given = orders[index] if index < len(orders) else None
            order = added if given is None else given
            new_document = [{"$literal": document}, {"_id": {"$literal": key}, "order": order}]
            saves.append(
                UpdateOne(
                    {"_id": key},
                    [{"$replaceWith": {"$mergeObjects": new_document}}],
                    upsert=True,
                )
            )
        removes = [DeleteOne({"_id": key}) for key in change["remove"]]
        if removes or saves:
            operations[name] = removes + saves
    return operations


class MongoDatabase:
    def __init__(self, database: Any) -> None:
        self._database = database

    def _collection(self, name: str) -> Any:
        return self._database[name]

    async def _prepare(self) -> int:
        """Finishes saving anything left halfway and returns the current revision."""
        state = await self._collection("state").find_one_and_update(
            {"_id": "data"},
            {"$setOnInsert": {"revision": 0}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        if state.get("pending") is not None:
            await self._apply(state["pending"], state["revision"])
        return state["revision"]

    async def _apply(self, changes: Changes, revision: int) -> None:
        for name, operations in write_operations(changes, revision).items():
            await self._collection(name).bulk_write(operations)
        await self._collection("state").update_one(
            {"_id": "data", "revision": revision}, {"$unset": {"pending": ""}}
        )

    async def _commit(self, revision: int, changes: Changes) -> int | None:
        """`None` if the data changed since that revision."""
        result = await self._collection("state").update_one(
            {"_id": "data", "revision": revision},
            {"$set": {"pending": changes, "revision": revision + 1}},
        )
        if not result.matched_count:
            return None
        await self._apply(changes, revision + 1)
        return revision + 1

    async def _read_raw(self, name: str) -> list[Document]:
        """The documents as they are in the database, in the order they were added."""
        return await self._collection(name).find().sort("order", 1).to_list()

    async def dump(self) -> tuple[int, Data]:
        """Everything stored, as it was at one revision."""
        for _ in range(ATTEMPTS):
            revision = await self._prepare()
            data = {name: await self._read_raw(name) for name in COLLECTIONS}
            state = await self._collection("state").find_one({"_id": "data"})
            # Nothing was saved while reading.
            if state and state["revision"] == revision and state.get("pending") is None:
                return revision, data
        raise DataChangedError("The data kept changing while it was read.")

    async def restore(self, data: dict[str, Any]) -> int:
        """Leaves everything as it was in a backup and returns the new revision."""
        for _ in range(ATTEMPTS):
            revision = await self._prepare()
            current = {name: await self._read_raw(name) for name in COLLECTIONS}
            new_revision = await self._commit(revision, restore_changes(current, data))
            if new_revision is not None:
                return new_revision
        raise DataChangedError("The data changed.")

    async def read_file(self, file_id: str) -> StoredFile | None:
        document = await self._collection("files").find_one({"_id": file_id})
        if document is None:
            return None
        return StoredFile(content_type=document["type"], data=bytes(document["data"]))

    async def restore_file(self, file_id: str, content_type: str, data: bytes) -> None:
        """Puts back an image with the id it had, if it is missing."""
        await self._collection("files").update_one(
            {"_id": file_id},
            {
                "$setOnInsert": {
                    "type": content_type,
                    "data": Binary(data),
                    "createdAt": datetime.now(UTC),
                }
            },
            upsert=True,
        )

    async def ping(self) -> None:
        await self._database.client.admin.command("ping")
