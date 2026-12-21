"""Reads the database address and the internal key from Infisical, as the rest of Ilusia does."""

from dataclasses import dataclass

import httpx
from pydantic import SecretStr

from app.core.config import Settings

TIMEOUT_SECONDS = 20


class InfisicalError(RuntimeError):
    """A secret could not be read; the message never carries a key."""


@dataclass(frozen=True)
class Secrets:
    """What the API needs to start."""

    mongodb_uri: str
    # What the Ilusia service sends in `X-Internal-Key`; never shown.
    internal_api_key: SecretStr


async def read_secrets(
    names: list[str], settings: Settings, client: httpx.AsyncClient
) -> dict[str, str]:
    """Signs in once with the machine identity and returns the value of each secret."""
    domain = settings.infisical_domain
    project = settings.infisical_project_id
    client_id = settings.infisical_client_id
    client_secret = settings.infisical_client_secret
    if not (domain and project and client_id and client_secret):
        missing = [
            name
            for name, value in (
                ("INFISICAL_DOMAIN", domain),
                ("INFISICAL_PROJECT_ID", project),
                ("INFISICAL_CLIENT_ID", client_id),
                ("INFISICAL_CLIENT_SECRET", client_secret),
            )
            if not value
        ]
        raise InfisicalError(f"Missing settings: {', '.join(missing)}.")
    base = domain.rstrip("/")
    values: dict[str, str] = {}
    try:
        login = await client.post(
            f"{base}/api/v1/auth/universal-auth/login",
            json={
                "clientId": client_id.get_secret_value(),
                "clientSecret": client_secret.get_secret_value(),
            },
        )
        if login.status_code != httpx.codes.OK:
            raise InfisicalError(f"Infisical answered {login.status_code} to the sign-in.")
        token = login.json()["accessToken"]
        for name in names:
            response = await client.get(
                f"{base}/api/v4/secrets/{name}",
                params={
                    "projectId": project,
                    "environment": settings.infisical_env,
                    "secretPath": "/",
                    "viewSecretValue": "true",
                    "expandSecretReferences": "true",
                },
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code != httpx.codes.OK:
                raise InfisicalError(
                    f"Infisical answered {response.status_code} when reading {name}."
                )
            values[name] = response.json()["secret"]["secretValue"]
    except httpx.HTTPError as error:
        raise InfisicalError(f"Infisical could not be reached ({type(error).__name__}).") from None
    return values


async def secrets(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> Secrets:
    """Those in the settings, and the ones missing there from Infisical."""
    given = {"MONGODB_URI": settings.mongodb_uri, "INTERNAL_API_KEY": settings.internal_api_key}
    values = {name: value.get_secret_value() for name, value in given.items() if value}
    missing = [name for name in given if name not in values]
    if missing:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            values |= await read_secrets(missing, settings, client)
    if not values["INTERNAL_API_KEY"].strip():
        raise InfisicalError("INTERNAL_API_KEY is empty.")
    return Secrets(values["MONGODB_URI"], SecretStr(values["INTERNAL_API_KEY"]))
