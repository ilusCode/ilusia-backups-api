"""Settings, from environment variables and, in the container, from Docker secrets."""

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SECRETS_DIR = Path("/run/secrets")


class Settings(BaseSettings):
    """What the API needs; each field is read from the variable of the same name, in capitals."""

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        # Docker secrets: one file per field, such as /run/secrets/infisical_client_secret.
        secrets_dir=SECRETS_DIR if SECRETS_DIR.is_dir() else None,
    )

    # The database can be given directly, which is handy outside the container...
    mongodb_uri: SecretStr | None = None
    # ...and so can the key the Ilusia service sends with each request; without either, they are
    # read from Infisical, where the store keeps them (INTERNAL_API_KEY), with a machine identity.
    internal_api_key: SecretStr | None = None
    infisical_domain: str | None = None
    infisical_project_id: str | None = None
    infisical_env: str = "dev"
    infisical_client_id: SecretStr | None = None
    infisical_client_secret: SecretStr | None = None

    # Where the backups are kept; in the container, the folder mounted there.
    backup_folder: Path = Path("/data/backups")
    # The name of that folder the backups screen shows, such as the one on the computer.
    backup_folder_label: str | None = None
    # Makes a backup when it starts and then every so often, if anything changed.
    auto_backups: bool = True
    backup_interval_seconds: float = 600
    # The time zone that decides which day each backup belongs to, when choosing which to keep.
    # Empty: the container's, as the Ilusia service does.
    time_zone: ZoneInfo | None = None

    # Only requests addressed to these names are served.
    allowed_hosts: list[str] = ["localhost", "127.0.0.1"]
    # How long to wait before stopping when it cannot start, so restarts do not try a wrong key
    # again and again: Infisical locks it for a while after several tries.
    startup_retry_seconds: float = 60
    # The interactive documentation at /docs, off unless asked for.
    enable_docs: bool = False

    @field_validator("backup_folder_label", mode="before")
    @classmethod
    def empty_is_none(cls, value: object) -> object:
        """Compose passes unset variables as empty."""
        return value or None

    @field_validator("time_zone", mode="before")
    @classmethod
    def zone(cls, value: object) -> object:
        """A name such as America/Mexico_City; empty, as compose passes it when unset, is none."""
        if not value:
            return None
        if not isinstance(value, str):
            return value
        try:
            return ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError(f"Unknown time zone: {value}.") from None


@lru_cache
def get_settings() -> Settings:
    return Settings()
