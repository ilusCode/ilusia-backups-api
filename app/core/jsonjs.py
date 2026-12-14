"""JSON written as JavaScript's `JSON.stringify` writes it, so backups match the Node service's."""

import json
from datetime import UTC, datetime
from typing import Any


def plain(value: Any) -> Any:
    """
    The value with the numbers as JavaScript has them: MongoDB may give back 5.0 for a 5 that
    the app saved, and JavaScript writes both as 5.
    """
    if value is None or isinstance(value, bool | str | int):
        return value
    if isinstance(value, float):
        return int(value) if value.is_integer() else value
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [plain(item) for item in value]
    if isinstance(value, datetime):
        moment = value.astimezone(UTC) if value.tzinfo else value
        return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
    raise TypeError(f"{type(value).__name__} cannot be saved in a backup.")


def dumps(value: Any) -> str:
    """Compact, and without escaping accents, like `JSON.stringify(value)`."""
    return json.dumps(plain(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
