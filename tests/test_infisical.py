import asyncio
import json

import httpx
import pytest

from app.core.infisical import InfisicalError, secrets
from tests.conftest import settings

KEYS = {
    "infisical_domain": "https://secrets.example/",
    "infisical_project_id": "project",
    "infisical_env": "dev",
    "infisical_client_id": "client-id",
    "infisical_client_secret": "very-secret",
}
VALUES = {"MONGODB_URI": "mongodb://db/x", "INTERNAL_API_KEY": "key-from-infisical"}


def transport(
    login_status: int = 200,
    secret_status: int = 200,
    calls: list | None = None,
    values: dict | None = None,
):
    values = VALUES if values is None else values

    def handle(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if request.url.path == "/api/v1/auth/universal-auth/login":
            return httpx.Response(login_status, json={"accessToken": "token"})
        name = request.url.path.rsplit("/", 1)[-1]
        if request.url.path.startswith("/api/v4/secrets/") and name in values:
            value = {"secret": {"secretKey": name, "secretValue": values[name]}}
            return httpx.Response(secret_status, json=value)
        return httpx.Response(404)

    return httpx.MockTransport(handle)


def from_infisical(**values):
    """The settings without the key given, so it comes from Infisical."""
    values.setdefault("internal_api_key", None)
    return settings(**KEYS, **values)


def test_reads_both_secrets_with_one_sign_in():
    calls: list[httpx.Request] = []
    found = asyncio.run(secrets(from_infisical(), transport(calls=calls)))
    assert found.mongodb_uri == "mongodb://db/x"
    assert found.internal_api_key.get_secret_value() == "key-from-infisical"

    login, uri, key = calls
    assert str(login.url) == "https://secrets.example/api/v1/auth/universal-auth/login"
    assert json.loads(login.content) == {"clientId": "client-id", "clientSecret": "very-secret"}
    assert uri.url.path.endswith("/MONGODB_URI")
    assert key.url.path.endswith("/INTERNAL_API_KEY")
    for secret in (uri, key):
        assert secret.headers["authorization"] == "Bearer token"
        assert secret.url.params["projectId"] == "project"
        assert secret.url.params["environment"] == "dev"


def test_prefers_what_is_given_directly():
    given = settings(mongodb_uri="mongodb://local/x", internal_api_key="local-key", **KEYS)
    found = asyncio.run(secrets(given, transport(login_status=500)))
    assert found.mongodb_uri == "mongodb://local/x"
    assert found.internal_api_key.get_secret_value() == "local-key"


def test_reads_only_what_is_missing():
    calls: list[httpx.Request] = []
    given = from_infisical(mongodb_uri="mongodb://local/x")
    found = asyncio.run(secrets(given, transport(calls=calls)))
    assert found.mongodb_uri == "mongodb://local/x"
    assert [call.url.path.rsplit("/", 1)[-1] for call in calls[1:]] == ["INTERNAL_API_KEY"]


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"login_status": 401}, "Infisical answered 401 to the sign-in."),
        ({"secret_status": 404}, "Infisical answered 404 when reading MONGODB_URI."),
        (
            {"values": {"MONGODB_URI": "mongodb://db/x"}},
            "Infisical answered 404 when reading INTERNAL_API_KEY.",
        ),
        ({"values": {**VALUES, "INTERNAL_API_KEY": " "}}, "INTERNAL_API_KEY is empty."),
    ],
)
def test_says_why_it_could_not_read_them(answer, message):
    with pytest.raises(InfisicalError, match=message) as problem:
        asyncio.run(secrets(from_infisical(), transport(**answer)))
    assert "very-secret" not in str(problem.value)
    assert "key-from-infisical" not in str(problem.value)


def test_names_what_is_missing():
    with pytest.raises(InfisicalError, match="INFISICAL_DOMAIN, INFISICAL_CLIENT_SECRET"):
        asyncio.run(
            secrets(
                settings(infisical_project_id="p", infisical_client_id="c", internal_api_key=None),
                transport(),
            )
        )


def test_hides_the_keys_when_shown():
    shown = repr(settings(**KEYS, internal_api_key="hidden-key"))
    assert "very-secret" not in shown
    assert "hidden-key" not in shown
