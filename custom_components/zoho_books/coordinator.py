"""DataUpdateCoordinator for Zoho Books."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import ZohoBooksClient
from .collectors import COLLECTOR_REGISTRY, ModuleCollector
from .const import (
    CONF_CURRENCY_CODE,
    CONF_ENABLED_MODULES,
    CONF_ORGANIZATION_ID,
    CONF_ORGANIZATION_NAME,
    CONF_SCAN_INTERVAL_MINUTES,
    DEFAULT_ENABLED_MODULES,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_CONCURRENT_REQUESTS,
)
from .exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
    ZohoBooksError,
    ZohoBooksRateLimitError,
    ZohoBooksScopeError,
)
from .models import OrganizationSummary, ZohoBooksSnapshot

_LOGGER = logging.getLogger(__name__)


@dataclass
class ZohoBooksRuntimeData:
    """Runtime objects stored on ZohoBooksConfigEntry.runtime_data."""

    client: ZohoBooksClient
    coordinator: ZohoBooksDataUpdateCoordinator
    organization_device_id: str


type ZohoBooksConfigEntry = ConfigEntry[ZohoBooksRuntimeData]


class ZohoBooksDataUpdateCoordinator(DataUpdateCoordinator[ZohoBooksSnapshot]):
    """Coordinate periodic polling across enabled Zoho Books module collectors."""

    config_entry: ZohoBooksConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ZohoBooksConfigEntry,
        client: ZohoBooksClient,
    ) -> None:
        """Initialize the coordinator."""
        interval_minutes = int(
            config_entry.options.get(
                CONF_SCAN_INTERVAL_MINUTES,
                DEFAULT_SCAN_INTERVAL_MINUTES,
            )
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{config_entry.data[CONF_ORGANIZATION_ID]}",
            update_interval=timedelta(minutes=interval_minutes),
        )
        self.client = client
        self._organization: OrganizationSummary | None = None
        self._warned_scope_modules: set[str] = set()

    @property
    def enabled_modules(self) -> frozenset[str]:
        """Return set of module keys enabled in entry options."""
        configured = self.config_entry.options.get(CONF_ENABLED_MODULES)
        if isinstance(configured, list):
            return frozenset(str(item) for item in configured)
        return frozenset(DEFAULT_ENABLED_MODULES)

    async def _async_fetch_organization(self) -> OrganizationSummary:
        """Fetch or refresh organization metadata, falling back to cached entry info."""
        target_id = str(self.config_entry.data[CONF_ORGANIZATION_ID])
        try:
            orgs = await self.client.async_get_organizations()
            for raw_org in orgs:
                if str(raw_org.get("organization_id")) == target_id:
                    self._organization = OrganizationSummary.from_api(raw_org)
                    return self._organization
        except ZohoBooksScopeError:
            if self._organization is not None:
                return self._organization
            _LOGGER.debug(
                "ZohoBooks.settings.READ scope unavailable; using stored organization metadata"
            )

        if self._organization is not None:
            return self._organization

        return OrganizationSummary(
            organization_id=target_id,
            name=str(
                self.config_entry.data.get(
                    CONF_ORGANIZATION_NAME,
                    f"Organization {target_id}",
                )
            ),
            currency_code=str(self.config_entry.data.get(CONF_CURRENCY_CODE, "USD")),
            currency_symbol=str(self.config_entry.data.get(CONF_CURRENCY_CODE, "USD")),
        )

    async def _async_update_data(self) -> ZohoBooksSnapshot:
        """Poll organization metadata and enabled module collectors."""
        try:
            organization = await self._async_fetch_organization()
        except ZohoBooksAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
            ) from err
        except ZohoBooksRateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
            ) from err
        except (ZohoBooksConnectionError, ZohoBooksError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": str(err)},
            ) from err

        now = _resolve_organization_now(organization, self.hass.config.time_zone)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

        enabled = self.enabled_modules
        semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        sections: dict[str, Any] = {}
        unavailable: set[str] = set()

        async def _run_collector(collector: ModuleCollector) -> None:
            if collector.key not in enabled:
                unavailable.add(collector.key)
                return

            async with semaphore:
                try:
                    sections[collector.key] = await collector.collect(
                        self.client,
                        organization,
                        now,
                    )
                except ZohoBooksScopeError as err:
                    unavailable.add(collector.key)
                    if collector.key not in self._warned_scope_modules:
                        self._warned_scope_modules.add(collector.key)
                        _LOGGER.warning(
                            "Skipping Zoho Books '%s' module because scope '%s' is not granted: %s",
                            collector.key,
                            collector.required_scope,
                            err,
                        )
                else:
                    self._warned_scope_modules.discard(collector.key)

        try:
            await asyncio.gather(*(_run_collector(collector) for collector in COLLECTOR_REGISTRY))
        except ZohoBooksAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
            ) from err
        except ZohoBooksRateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
            ) from err
        except (ZohoBooksConnectionError, ZohoBooksError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="communication_error",
                translation_placeholders={"error": str(err)},
            ) from err

        return ZohoBooksSnapshot(
            organization=organization,
            fetched_at=dt_util.utcnow(),
            month_start=month_start,
            sections=sections,
            unavailable_modules=frozenset(unavailable),
        )


def _resolve_organization_now(
    organization: OrganizationSummary,
    fallback_tz_name: str | None,
) -> datetime:
    """Return current timezone-aware datetime in the organization's timezone."""
    for tz_candidate in (organization.time_zone, fallback_tz_name):
        if not tz_candidate:
            continue
        try:
            tz = ZoneInfo(tz_candidate)
            return datetime.now(tz=tz)
        except ZoneInfoNotFoundError:
            continue
    return dt_util.now()
