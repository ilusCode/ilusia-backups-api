from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from tests.conftest import settings


def test_reads_the_time_zone():
    assert settings(time_zone="America/Mexico_City").time_zone == ZoneInfo("America/Mexico_City")


def test_empty_settings_are_unset(monkeypatch):
    # Compose passes TIME_ZONE and BACKUP_FOLDER_LABEL empty when they are not set.
    monkeypatch.setenv("TIME_ZONE", "")
    monkeypatch.setenv("BACKUP_FOLDER_LABEL", "")
    read = settings()
    assert read.time_zone is None
    assert read.backup_folder_label is None


def test_refuses_an_unknown_time_zone():
    with pytest.raises(ValidationError):
        settings(time_zone="Nowhere/City")
