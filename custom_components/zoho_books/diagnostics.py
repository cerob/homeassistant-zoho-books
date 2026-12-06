"""Diagnostics support for Zoho Books."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, is_dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .const import CONF_CREDENTIAL_VALUE
from .coordinator import ZohoBooksConfigEntry

TO_REDACT: frozenset[str] = frozenset(
    {
        CONF_CLIENT_ID,
        CONF_CLIENT_SECRET,
        CONF_CREDENTIAL_VALUE,
        CONF_TOKEN,
        "access_token",
        "account_number",
        "code",
        "email",
        "refresh_token",
        "routing_number",
    }
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: ZohoBooksConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a Zoho Books config entry."""
    del hass
    coordinator = entry.runtime_data.coordinator
    serialized_snapshot = _serialize_value(coordinator.data)

    return {
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "coordinator": {
            "last_update_success": coordinator.last_update_success,
            "update_interval_seconds": (
                coordinator.update_interval.total_seconds() if coordinator.update_interval else None
            ),
            "enabled_modules": sorted(coordinator.enabled_modules),
        },
        "snapshot": async_redact_data(serialized_snapshot, TO_REDACT),
    }


def _serialize_value(value: Any) -> Any:
    """Recursively convert dataclasses, Decimals, datetimes, and sets into JSON-safe types."""
    if is_dataclass(value) and not isinstance(value, type):
        return _serialize_value(asdict(value))
    if isinstance(value, Mapping):
        return {str(k): _serialize_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(_serialize_value(item) for item in value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    return value
