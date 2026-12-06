"""The Zoho Books integration for Home Assistant."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow, device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType

from .api import ZohoBooksClient
from .auth import (
    AbstractZohoAuth,
    OAuth2SessionZohoAuth,
    SelfClientZohoAuth,
    ZohoOAuth2Implementation,
    get_region_config,
)
from .const import (
    AUTH_MODE_OAUTH2,
    AUTH_MODE_SELF_CLIENT,
    CONF_AUTH_MODE,
    CONF_ORGANIZATION_ID,
    CONF_REGION,
    DEFAULT_REGION,
    DOMAIN,
    MANUFACTURER,
    PLATFORMS,
)
from .coordinator import (
    ZohoBooksConfigEntry,
    ZohoBooksDataUpdateCoordinator,
    ZohoBooksRuntimeData,
)

__all__ = [
    "ZohoBooksConfigEntry",
    "ZohoBooksRuntimeData",
    "async_setup_entry",
    "async_unload_entry",
]


async def async_setup_entry(hass: HomeAssistant, entry: ZohoBooksConfigEntry) -> bool:
    """Set up Zoho Books from a config entry."""
    session = async_get_clientsession(hass)
    region = str(entry.data.get(CONF_REGION, DEFAULT_REGION))
    auth_mode = str(entry.data.get(CONF_AUTH_MODE, AUTH_MODE_OAUTH2))

    auth: AbstractZohoAuth
    if auth_mode == AUTH_MODE_SELF_CLIENT:
        auth = SelfClientZohoAuth(hass, entry, session)
    else:
        implementation = await config_entry_oauth2_flow.async_get_config_entry_implementation(
            hass,
            entry,
        )
        if isinstance(implementation, ZohoOAuth2Implementation):
            implementation = implementation.with_region(region)
        oauth_session = config_entry_oauth2_flow.OAuth2Session(
            hass,
            entry,
            implementation,
        )
        auth = OAuth2SessionZohoAuth(oauth_session, fallback_region=region)

    organization_id = str(entry.data[CONF_ORGANIZATION_ID])
    client = ZohoBooksClient(session, auth, organization_id=organization_id)
    coordinator = ZohoBooksDataUpdateCoordinator(hass, entry, client)

    await coordinator.async_config_entry_first_refresh()

    org = coordinator.data.organization
    region_cfg = get_region_config(region)
    model = f"Zoho Books ({org.plan_name.title()})" if org.plan_name else "Zoho Books"
    org_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, org.organization_id)},
        entry_type=DeviceEntryType.SERVICE,
        manufacturer=MANUFACTURER,
        name=org.name,
        model=model,
        configuration_url=f"{region_cfg.web_domain}/app/{org.organization_id}",
    )

    entry.runtime_data = ZohoBooksRuntimeData(
        client=client,
        coordinator=coordinator,
        organization_device_id=org_device.id,
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZohoBooksConfigEntry) -> bool:
    """Unload a Zoho Books config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
