"""Reads the database address from Infisical, as the rest of Ilusia does."""

import httpx

from app.core.config import Settings

TIMEOUT_SECONDS = 20


class InfisicalError(RuntimeError):
    """A secret could not be read; the message never carries a key."""


async def read_secret(name: str, settings: Settings, client: httpx.AsyncClient) -> str:
    """Signs in with the machine identity and returns the value of one secret."""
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
        response = await client.get(
            f"{base}/api/v4/secrets/{name}",
            params={
                "projectId": project,
                "environment": settings.infisical_env,
                "secretPath": "/",
                "viewSecretValue": "true",
                "expandSecretReferences": "true",
            },
            headers={"Authorization": f"Bearer {login.json()['accessToken']}"},
        )
    except httpx.HTTPError as error:
        raise InfisicalError(f"Infisical could not be reached ({type(error).__name__}).") from None
    if response.status_code != httpx.codes.OK:
        raise InfisicalError(f"Infisical answered {response.status_code} when reading {name}.")
    return response.json()["secret"]["secretValue"]


async def mongodb_uri(settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> str:
    """The one in the settings if there is one; otherwise, the one in Infisical."""
    if settings.mongodb_uri:
        return settings.mongodb_uri.get_secret_value()
    async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
        return await read_secret("MONGODB_URI", settings, client)
