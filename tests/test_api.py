import pytest
from fastapi.testclient import TestClient

from app.core.infisical import InfisicalError
from app.main import create_app
from tests.conftest import KEY_HEADER, MemoryDatabase, settings


def test_lists_makes_and_restores_backups(client, database):
    assert client.get("/api/backups").json()["backups"] == []
    assert client.post("/api/backups").json() == {"created": True}
    assert client.post("/api/backups").json() == {"created": False}

    answer = client.get("/api/backups")
    assert answer.headers["cache-control"] == "no-store"
    listed = answer.json()
    assert listed["failed"] is False
    assert listed["folder"].endswith("backups")
    [backup] = listed["backups"]
    assert set(backup) == {"id", "date", "products", "sales", "customers"}

    database.data["sales"] = []
    database.revision += 1
    assert client.post("/api/restore", json={"id": backup["id"]}).json() == {"revision": 9}
    assert len(database.data["sales"]) == 1


def test_answers_errors_as_the_node_service_does(client, database):
    assert client.post("/api/restore", json={"id": "nope"}).json() == {
        "error": "The backup does not exist."
    }
    assert client.post("/api/restore", json={"id": "nope"}).status_code == 400
    assert client.post("/api/restore", json={}).status_code == 400
    assert client.post("/api/restore", content=b"not json").status_code == 400
    assert client.get("/api/other").json() == {"error": "Not found."}

    client.post("/api/backups")
    backup = client.get("/api/backups").json()["backups"][0]["id"]
    database.conflicts = 5
    conflict = client.post("/api/restore", json={"id": backup})
    assert conflict.status_code == 409

    database.reachable = False
    down = client.post("/api/backups")
    assert down.status_code == 503
    assert down.json() == {"error": "The database could not be used."}
    assert client.get("/api/backups").json()["failed"] is True


def test_answers_only_to_this_computer(client):
    assert client.get("/api/backups", headers={"Host": "evil.example"}).status_code == 400


def test_health(client, database, tmp_path):
    client.post("/api/backups")
    assert client.get("/health").json() == {"status": "ok"}
    database.reachable = False
    assert client.get("/health").status_code == 503


def test_health_fails_without_the_folder(tmp_path):
    app = create_app(
        settings(backup_folder=tmp_path / "missing", auto_backups=False), MemoryDatabase()
    )
    with TestClient(app, base_url="http://127.0.0.1:4320") as client:
        answer = client.get("/health")
    assert answer.status_code == 503
    assert answer.json() == {"error": "The backup folder could not be used."}


def test_backs_up_on_start(tmp_path):
    app = create_app(settings(backup_folder=tmp_path / "b"), MemoryDatabase())
    with TestClient(app, base_url="http://127.0.0.1:4320", headers=KEY_HEADER) as client:
        backups = []
        for _ in range(50):
            backups = client.get("/api/backups").json()["backups"]
            if backups:
                break
    assert len(backups) == 1


def test_no_docs_unless_asked(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


@pytest.mark.parametrize("headers", [{}, {"X-Internal-Key": "wrong"}, {"X-Internal-Key": ""}])
def test_answers_only_the_ilusia_service(client, database, headers):
    client.headers.pop("X-Internal-Key")
    for answer in (
        client.get("/api/backups", headers=headers),
        client.post("/api/backups", headers=headers),
        client.post("/api/restore", json={"id": "2026-12-09T23-50-00-000Z"}, headers=headers),
    ):
        assert answer.status_code == 403
        assert answer.json() == {"error": "Only the Ilusia service may call this API."}
        assert answer.headers["cache-control"] == "no-store"
    assert client.get("/api/backups", headers=KEY_HEADER).json()["backups"] == []


def test_the_health_check_needs_no_key(client):
    client.post("/api/backups")  # with the key: it makes the folder the check looks at
    client.headers.pop("X-Internal-Key")
    assert client.get("/health").status_code == 200


def test_does_not_start_without_a_key(tmp_path):
    app = create_app(
        settings(backup_folder=tmp_path / "b", internal_api_key=None), MemoryDatabase()
    )
    starting = TestClient(app, base_url="http://127.0.0.1:4320")
    with pytest.raises(InfisicalError, match=r"INTERNAL_API_KEY is missing\."), starting:
        pass
