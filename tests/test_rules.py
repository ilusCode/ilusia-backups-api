from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from app.core.jsonjs import dumps
from app.repositories.database import restore_changes, write_operations
from app.services.backups import (
    MissingBackupError,
    date_of,
    ids_to_keep,
    image_ids,
    iso_date,
    new_id,
)
from tests.conftest import sample_data


def test_writes_json_as_javascript_does():
    value = {"b": 5.0, "a": [1.5, -0.0, True, None], "name": "Café ñ", "n": 2**40}
    assert dumps(value) == '{"b":5,"a":[1.5,0,true,null],"name":"Café ñ","n":1099511627776}'
    moment = datetime(2026, 12, 9, 23, 50, 0, 123456, tzinfo=UTC)
    assert dumps({"at": moment}) == '{"at":"2026-12-09T23:50:00.123Z"}'
    with pytest.raises(TypeError):
        dumps({"x": object()})


def test_names_backups_as_the_node_service_does():
    moment = datetime(2026, 12, 9, 23, 50, 7, 45000, tzinfo=UTC)
    assert new_id(moment) == "2026-12-09T23-50-07-045Z"
    assert date_of("2026-12-09T23-50-07-045Z") == moment
    assert iso_date("2026-12-09T23-50-07-045Z") == "2026-12-09T23:50:07.045Z"
    with pytest.raises(MissingBackupError):
        date_of("../2026-12-09T23-50-07-045Z")


def ids(*moments: str) -> list[str]:
    return [new_id(datetime.fromisoformat(m).replace(tzinfo=UTC)) for m in moments]


def test_keeps_the_newest_twenty():
    many = ids(*(f"2026-12-09T10:{minute:02d}:00" for minute in range(30)))
    kept = ids_to_keep(many)
    assert sorted(kept, reverse=True) == sorted(many, reverse=True)[:20]


def test_keeps_the_last_of_each_day_and_month():
    same_day = ids(*(f"2026-12-09T10:{minute:02d}:00" for minute in range(25)))
    older = ids("2026-12-08T09:00:00", "2026-12-08T20:00:00", "2026-11-03T08:00:00")
    kept = set(ids_to_keep(same_day + older))
    assert ids("2026-12-08T20:00:00")[0] in kept
    assert ids("2026-12-08T09:00:00")[0] not in kept
    assert ids("2026-11-03T08:00:00")[0] in kept
    assert len(kept) == 22


def test_counts_the_days_in_the_time_zone_given():
    # Both are on December 9 in UTC; in Mexico City, 01:00 UTC is still December 8.
    later, earlier = ids("2026-12-09T07:00:00", "2026-12-09T01:00:00")
    newer = ids(*(f"2026-12-10T10:{minute:02d}:00" for minute in range(20)))
    in_utc = set(ids_to_keep([later, earlier, *newer], UTC))
    in_mexico = set(ids_to_keep([later, earlier, *newer], ZoneInfo("America/Mexico_City")))
    assert later in in_utc and earlier not in in_utc
    assert later in in_mexico and earlier in in_mexico


def test_finds_the_photos_of_the_products():
    data = {"images": [{"files": ["a-1", "../x", "b_2", 5]}, {"files": None}, {}]}
    assert image_ids(data) == ["a-1", "b_2"]


def test_restores_only_what_is_different():
    current = sample_data()
    wanted = sample_data()
    # The same price, as MongoDB gives it back (120.0) and as the backup has it (120).
    wanted["products"][0]["price"] = 120
    wanted["products"][1]["price"] = 90
    wanted["sales"] = []
    wanted["customers"] = [{"_id": "c1", "id": "c1", "name": "Ana"}]
    del wanted["orders"]
    changes = restore_changes(current, wanted)
    assert changes["products"] == {
        "save": [{"id": "p2", "name": "Taza", "price": 90}],
        "remove": [],
        "orders": [100_001],
    }
    assert changes["sales"] == {"save": [], "remove": ["s1"], "orders": []}
    assert changes["customers"] == {
        "save": [{"id": "c1", "name": "Ana"}],
        "remove": [],
        "orders": [None],
    }
    # A backup from before a collection existed leaves it as it is.
    assert "orders" not in changes


def test_writes_as_the_node_service_does():
    changes = {
        "categories": {"save": [{"name": "Tazas"}], "remove": ["Old"]},
        "products": {
            "save": [{"id": "p1", "name": "Café"}, {"id": "p2"}],
            "remove": [],
            "orders": [None, 42],
        },
        "sales": {"save": [], "remove": []},
    }
    operations = write_operations(changes, 3)
    assert list(operations) == ["categories", "products"]
    remove, category = operations["categories"]
    assert remove._filter == {"_id": "Old"}
    assert category._filter == {"_id": "Tazas"}
    assert category._doc == [
        {
            "$replaceWith": {
                "$mergeObjects": [
                    {"$literal": {"name": "Tazas"}},
                    {"_id": {"$literal": "Tazas"}, "order": {"$ifNull": ["$order", 300_000]}},
                ]
            }
        }
    ]
    assert category._upsert is True
    first, second = operations["products"]
    added = first._doc[0]["$replaceWith"]["$mergeObjects"][1]["order"]
    assert added == {"$ifNull": ["$order", 300_001]}
    assert second._doc[0]["$replaceWith"]["$mergeObjects"][1]["order"] == 42
