"""Reading and restoring the data with the code that talks to MongoDB, on one in memory."""

import asyncio
import copy
from typing import Any

import pytest
from pymongo.errors import AutoReconnect

from app.repositories.database import (
    ATTEMPTS,
    COLLECTIONS,
    DataChangedError,
    MongoDatabase,
    StoredFile,
)
from tests.conftest import PNG, sample_data
from tests.mongo import MemoryMongo

run = asyncio.run


def stored(mongo: MemoryMongo) -> dict[str, list[dict[str, Any]]]:
    """What each collection holds, by `_id`."""
    return {name: sorted(mongo[name].documents, key=lambda d: d["_id"]) for name in COLLECTIONS}


def state(mongo: MemoryMongo) -> dict[str, Any]:
    (document,) = mongo["state"].documents
    return document


@pytest.fixture
def mongo() -> MemoryMongo:
    mongo = MemoryMongo()
    for name, documents in sample_data().items():
        mongo[name].documents = documents
    mongo["state"].documents = [{"_id": "data", "revision": 7}]
    return mongo


@pytest.fixture
def database(mongo) -> MongoDatabase:
    return MongoDatabase(mongo)


def app_saves(mongo: MemoryMongo, times: int) -> None:
    """The app saves another price while the products are read, the first `times` times."""
    left = times

    def save(name: str) -> None:
        nonlocal left
        if name == "products" and left:
            left -= 1
            mongo["products"].documents[0]["price"] += 1
            state(mongo)["revision"] += 1

    mongo.on_read = save


def test_reads_an_empty_database():
    mongo = MemoryMongo()
    assert run(MongoDatabase(mongo).dump()) == (0, {name: [] for name in COLLECTIONS})
    assert state(mongo) == {"_id": "data", "revision": 0}


def test_reads_everything_in_the_order_it_was_added(mongo, database):
    mongo["products"].documents.reverse()
    assert run(database.dump()) == (7, sample_data())
    assert mongo.written == []


def test_reads_again_if_the_app_saves_meanwhile(mongo, database):
    app_saves(mongo, 1)
    revision, data = run(database.dump())
    assert revision == 8
    assert data["products"][0]["price"] == 121


def test_stops_reading_if_the_app_never_stops_saving(mongo, database):
    app_saves(mongo, ATTEMPTS)
    with pytest.raises(DataChangedError):
        run(database.dump())


def test_finishes_a_save_left_halfway_before_reading(mongo, database):
    state(mongo)["pending"] = {
        "products": {"save": [{"id": "p3", "name": "Plato"}], "remove": ["p1"]},
    }
    revision, data = run(database.dump())
    assert revision == 7
    assert [d["_id"] for d in data["products"]] == ["p2", "p3"]
    assert data["products"][1] == {"_id": "p3", "id": "p3", "name": "Plato", "order": 700_000}
    assert state(mongo) == {"_id": "data", "revision": 7}


def test_restores_the_data_as_it_was(mongo, database):
    backup = sample_data()
    # Since the backup: a price changed, a product was deleted, and a sale and a customer added.
    mongo["products"].documents = [backup["products"][0] | {"price": 150}]
    mongo["sales"].documents.append({"_id": "s2", "id": "s2", "total": 85.5, "order": 600_000})
    mongo["customers"].documents = [{"_id": "c1", "id": "c1", "name": "Ana", "order": 600_001}]

    assert run(database.restore(copy.deepcopy(backup))) == 8
    assert stored(mongo) == backup
    assert state(mongo) == {"_id": "data", "revision": 8}
    # What had not changed is not written.
    assert mongo.written == ["products", "sales", "customers"]
    assert run(database.dump()) == (8, backup)


def test_restores_text_that_looks_like_an_expression(mongo, database):
    backup = sample_data(customers=[{"_id": "$name", "id": "$name", "name": "$order", "order": 9}])
    run(database.restore(copy.deepcopy(backup)))
    assert stored(mongo) == backup


def test_restoring_leaves_alone_what_the_backup_does_not_have(mongo, database):
    mongo["orders"].documents = [{"_id": "o1", "id": "o1", "order": 5}]
    old_backup = sample_data()
    del old_backup["orders"]
    run(database.restore(old_backup))
    assert mongo["orders"].documents == [{"_id": "o1", "id": "o1", "order": 5}]


def test_restores_again_if_the_app_saves_meanwhile(mongo, database):
    app_saves(mongo, 1)
    assert run(database.restore(sample_data())) == 9
    assert stored(mongo) == sample_data()


def test_changes_nothing_if_the_app_never_stops_saving(mongo, database):
    app_saves(mongo, ATTEMPTS)
    with pytest.raises(DataChangedError):
        run(database.restore(sample_data(sales=[])))
    assert mongo.written == []
    assert [d["_id"] for d in mongo["sales"].documents] == ["s1"]
    assert "pending" not in state(mongo)


def test_a_restore_cut_off_halfway_is_finished_later(mongo, database):
    backup = sample_data(products=[], sales=[])

    def cut_off(name: str) -> None:
        if name == "sales":
            raise AutoReconnect("connection closed")

    mongo.on_write = cut_off
    with pytest.raises(AutoReconnect):
        run(database.restore(copy.deepcopy(backup)))
    # The products are already restored and the sales are not.
    assert mongo["products"].documents == []
    assert mongo["sales"].documents != []

    mongo.on_write = lambda _: None
    assert run(database.dump()) == (8, backup)
    assert state(mongo) == {"_id": "data", "revision": 8}


def test_puts_back_only_the_missing_photos(mongo, database):
    run(database.restore_file("photo-1", "image/png", PNG))
    assert run(database.read_file("photo-1")) == StoredFile("image/png", PNG)
    assert mongo["files"].documents[0]["createdAt"].tzinfo is not None

    run(database.restore_file("photo-1", "image/jpeg", b"other"))
    assert run(database.read_file("photo-1")) == StoredFile("image/png", PNG)
    assert run(database.read_file("photo-2")) is None


def test_asks_mongodb_whether_it_answers(mongo, database):
    run(database.ping())
    assert mongo.commands == ["ping"]
