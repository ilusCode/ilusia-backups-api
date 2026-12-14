import asyncio
import json

import httpx
import pytest

from app.core.infisical import InfisicalError, mongodb_uri
from tests.conftest import settings

KEYS = {
    "infisical_domain": "https://secrets.example/",
    "infisical_project_id": "project",
    "infisical_env": "dev",
    "infisical_client_id": "client-id",
    "infisical_client_secret": "very-secret",
}


def transport(login_status: int = 200, secret_status: int = 200, calls: list | None = None):
    def handle(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(request)
        if request.url.path == "/api/v1/auth/universal-auth/login":
            return httpx.Response(login_status, json={"accessToken": "token"})
        if request.url.path == "/api/v4/secrets/MONGODB_URI":
            value = {"secret": {"secretKey": "MONGODB_URI", "secretValue": "mongodb://db/x"}}
            return httpx.Response(secret_status, json=value)
        return httpx.Response(404)

    return httpx.MockTransport(handle)


def test_reads_the_database_address_from_infisical():
    calls: list[httpx.Request] = []
    uri = asyncio.run(mongodb_uri(settings(**KEYS), transport(calls=calls)))
    assert uri == "mongodb://db/x"

    login, secret = calls
    assert str(login.url) == "https://secrets.example/api/v1/auth/universal-auth/login"
    assert json.loads(login.content) == {"clientId": "client-id", "clientSecret": "very-secret"}
    assert secret.headers["authorization"] == "Bearer token"
    assert secret.url.params["projectId"] == "project"
    assert secret.url.params["environment"] == "dev"


def test_prefers_an_address_given_directly():
    given = settings(mongodb_uri="mongodb://local/x", **KEYS)
    assert asyncio.run(mongodb_uri(given, transport(login_status=500))) == "mongodb://local/x"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ({"login_status": 401}, "Infisical answered 401 to the sign-in."),
        ({"secret_status": 404}, "Infisical answered 404 when reading MONGODB_URI."),
    ],
)
def test_says_why_it_could_not_read_it(answer, message):
    with pytest.raises(InfisicalError, match=message) as problem:
        asyncio.run(mongodb_uri(settings(**KEYS), transport(**answer)))
    assert "very-secret" not in str(problem.value)


def test_names_what_is_missing():
    with pytest.raises(InfisicalError, match="INFISICAL_DOMAIN, INFISICAL_CLIENT_SECRET"):
        asyncio.run(
            mongodb_uri(settings(infisical_project_id="p", infisical_client_id="c"), transport())
        )


def test_hides_the_keys_when_shown():
    shown = repr(settings(**KEYS))
    assert "very-secret" not in shown
