import asyncio
import gzip
import json
import os
import stat

import pytest

from app.repositories.database import DataChangedError
from app.services.backups import BackupService, MissingBackupError
from tests.conftest import PNG


def run(coroutine):
    return asyncio.run(coroutine)


def files_in(folder):
    return sorted(name for name in os.listdir(folder.path) if name.endswith(".json.gz"))


def test_makes_a_backup_as_the_node_service_does(service, folder):
    assert run(service.create()) is True
    [name] = files_in(folder)
    content = (folder.path / name).read_bytes()
    text = gzip.decompress(content).decode()
    # Compact, with the numbers as JavaScript writes them.
    assert text.startswith('{"version":1,"revision":7,"data":{"products":[{"_id":"p1"')
    assert '"price":120,' in text and '"order":100000}' in text
    assert json.loads(text)["data"]["products"][1]["price"] == 85.5
    # Only its owner can read it, and the photo is saved apart.
    assert stat.S_IMODE((folder.path / name).stat().st_mode) == 0o600
    assert (folder.images / "photo-1.png").read_bytes() == PNG
    assert not any(n.endswith(".part") for n in os.listdir(folder.path))


def test_does_nothing_when_nothing_changed(service, database, folder):
    assert run(service.create()) is True
    assert run(service.create()) is False
    database.revision += 1
    assert run(service.create()) is True
    assert len(files_in(folder)) == 2


def test_lists_the_backups_newest_first(service, database, folder):
    run(service.create())
    database.revision += 1
    database.data["sales"] = []
    run(service.create())
    found = run(service.list())
    assert found.folder == str(folder.path)
    assert found.failed is False
    assert [b.sales for b in found.backups] == [0, 1]
    assert found.backups[0].products == 2
    assert found.backups[0].date.endswith("Z")


def test_shows_the_folder_name_given(database, folder):
    service = BackupService(database, folder, label="/Volumes/Store/Backups")
    assert run(service.list()).folder == "/Volumes/Store/Backups"


def test_says_when_the_last_one_failed(service, database):
    database.reachable = False
    with pytest.raises(Exception, match="no server"):
        run(service.create())
    assert run(service.list()).failed is True
    database.reachable = True
    run(service.create())
    assert run(service.list()).failed is False


def test_reads_the_backups_of_the_node_service(service, folder):
    folder.prepare()
    node_backup = (
        '{"version":1,"revision":3,"data":'
        '{"products":[],"sales":[{"id":"s"}],"customers":[],"images":[]}}'
    )
    (folder.path / "2026-12-09T23-50-00-000Z.json.gz").write_bytes(
        gzip.compress(node_backup.encode())
    )
    [backup] = run(service.list()).backups
    assert (backup.id, backup.revision, backup.sales) == ("2026-12-09T23-50-00-000Z", 3, 1)
    assert backup.date == "2026-12-09T23:50:00.000Z"


def write_old_backups(folder, count, images=()):
    folder.prepare()
    content = {
        "version": 1,
        "revision": 1,
        "data": {"products": [], "sales": [], "customers": [], "images": [{"files": list(images)}]},
    }
    for minute in range(count):
        name = f"2026-11-01T10-{minute:02d}-00-000Z.json.gz"
        (folder.path / name).write_bytes(gzip.compress(json.dumps(content).encode()))


def test_deletes_the_backups_and_photos_no_longer_needed(service, folder):
    write_old_backups(folder, 25, images=["old-photo"])
    (folder.images / "old-photo.jpeg").write_bytes(b"old")
    run(service.create())
    names = files_in(folder)
    # The 20 newest, and the last of each day and month: here, the new one and 19 old ones.
    assert len(names) == 20
    assert "2026-11-01T10-24-00-000Z.json.gz" in names
    assert "2026-11-01T10-05-00-000Z.json.gz" not in names
    assert (folder.images / "old-photo.jpeg").exists()
    assert (folder.images / "photo-1.png").exists()


def test_deletes_photos_no_backup_uses(service, folder):
    folder.prepare()
    (folder.images / "unused.webp").write_bytes(b"x")
    run(service.create())
    assert not (folder.images / "unused.webp").exists()


def test_keeps_every_photo_when_a_backup_is_damaged(service, folder):
    folder.prepare()
    (folder.path / "2026-11-01T10-00-00-000Z.json.gz").write_bytes(b"not gzip")
    (folder.images / "unused.webp").write_bytes(b"x")
    run(service.create())
    assert (folder.images / "unused.webp").exists()
    assert len(run(service.list()).backups) == 1


def test_restores_a_backup(service, database, folder):
    run(service.create())
    [backup] = run(service.list()).backups
    database.data["products"] = []
    database.revision += 1
    del database.files["photo-1"]
    revision = run(service.restore(backup.id))
    assert revision == database.revision == 9
    assert [p["id"] for p in database.data["products"]] == ["p1", "p2"]
    # The photo is back, and what there was before was backed up first.
    assert database.files["photo-1"].data == PNG
    assert database.files["photo-1"].content_type == "image/png"
    assert len(files_in(folder)) == 2


def test_restores_only_backups_that_exist(service):
    run(service.create())
    for wrong in ["../../etc/passwd", "nope", "2020-01-01T00-00-00-000Z"]:
        with pytest.raises(MissingBackupError):
            run(service.restore(wrong))


def test_says_when_the_data_kept_changing(service, database):
    run(service.create())
    [backup] = run(service.list()).backups
    database.conflicts = 1
    with pytest.raises(DataChangedError):
        run(service.restore(backup.id))


def test_backs_up_every_so_often_until_stopped(service, database, folder):
    async def scenario():
        stop = asyncio.Event()
        task = asyncio.create_task(service.run(0.01, stop))
        await asyncio.sleep(0.05)
        database.revision += 1
        await asyncio.sleep(0.05)
        stop.set()
        await task

    run(scenario())
    assert len(files_in(folder)) == 2


def test_never_names_two_backups_alike(service, database, folder):
    for _ in range(5):
        database.revision += 1
        run(service.create())
    assert len(files_in(folder)) == 5
