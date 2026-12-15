"""
A MongoDB in memory, with only what `MongoDatabase` uses, so the tests run the real code that reads
and restores the data without a database. Anything else it is asked for fails.
"""

import copy
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from pymongo import DeleteOne, ReturnDocument, UpdateOne

type Document = dict[str, Any]


def _value(expression: Any, document: Document) -> Any:
    """The value of an aggregation expression, for the ones the writes use."""
    if isinstance(expression, str) and expression.startswith("$"):
        return document.get(expression[1:])
    if not isinstance(expression, dict):
        return expression
    if "$literal" in expression:
        return expression["$literal"]
    if "$ifNull" in expression:
        first, otherwise = (_value(e, document) for e in expression["$ifNull"])
        return otherwise if first is None else first
    if "$mergeObjects" in expression:
        merged: Document = {}
        for part in expression["$mergeObjects"]:
            merged |= _value(part, document)
        return merged
    assert not any(key.startswith("$") for key in expression), expression
    return {key: _value(value, document) for key, value in expression.items()}


def _updated(document: Document, update: Any, inserted: bool) -> Document:
    if isinstance(update, list):
        for stage in update:
            assert list(stage) == ["$replaceWith"], stage
            document = _value(stage["$replaceWith"], document)
        return document
    assert set(update) <= {"$set", "$unset", "$setOnInsert"}, update
    changed = document | update.get("$set", {})
    if inserted:
        changed |= update.get("$setOnInsert", {})
    return {key: value for key, value in changed.items() if key not in update.get("$unset", {})}


class Cursor:
    def __init__(self, documents: list[Document]) -> None:
        self._documents = documents

    def sort(self, key: str, direction: int) -> "Cursor":
        assert direction == 1
        # As in MongoDB, the documents without the field come first.
        self._documents.sort(key=lambda d: (d.get(key) is not None, d.get(key) or 0))
        return self

    async def to_list(self) -> list[Document]:
        return self._documents


class Collection:
    def __init__(self, mongo: "MemoryMongo", name: str) -> None:
        self._mongo = mongo
        self._name = name
        self.documents: list[Document] = []

    def _index(self, query: Document) -> int | None:
        for index, document in enumerate(self.documents):
            if all(key in document and document[key] == value for key, value in query.items()):
                return index
        return None

    def _update(self, query: Document, update: Any, upsert: bool) -> bool:
        """Whether a document matched."""
        index = self._index(query)
        if index is not None:
            self.documents[index] = copy.deepcopy(_updated(self.documents[index], update, False))
        elif upsert:
            self.documents.append(copy.deepcopy(_updated(dict(query), update, True)))
        return index is not None

    def find(self) -> Cursor:
        found = copy.deepcopy(self.documents)
        self._mongo.was_read(self._name)
        return Cursor(found)

    async def find_one(self, query: Document) -> Document | None:
        index = self._index(query)
        return None if index is None else copy.deepcopy(self.documents[index])

    async def find_one_and_update(
        self, query: Document, update: Any, *, upsert: bool, return_document: bool
    ) -> Document | None:
        assert return_document == ReturnDocument.AFTER
        self._update(query, update, upsert)
        return await self.find_one(query)

    async def update_one(self, query: Document, update: Any, upsert: bool = False) -> Any:
        return SimpleNamespace(matched_count=int(self._update(query, update, upsert)))

    async def bulk_write(self, operations: list[Any]) -> None:
        self._mongo.will_write(self._name)
        for operation in operations:
            if isinstance(operation, DeleteOne):
                index = self._index(operation._filter)
                if index is not None:
                    del self.documents[index]
            else:
                assert isinstance(operation, UpdateOne), operation
                self._update(operation._filter, operation._doc, bool(operation._upsert))


class MemoryMongo:
    def __init__(self) -> None:
        self._collections: dict[str, Collection] = {}
        self.client = SimpleNamespace(admin=self)
        self.commands: list[str] = []
        # The collections written, in order.
        self.written: list[str] = []
        # Called after a collection is read and before one is written, with its name.
        self.on_read: Callable[[str], None] = lambda _: None
        self.on_write: Callable[[str], None] = lambda _: None

    def __getitem__(self, name: str) -> Collection:
        return self._collections.setdefault(name, Collection(self, name))

    def was_read(self, name: str) -> None:
        self.on_read(name)

    def will_write(self, name: str) -> None:
        self.on_write(name)
        self.written.append(name)

    async def command(self, name: str) -> None:
        self.commands.append(name)
