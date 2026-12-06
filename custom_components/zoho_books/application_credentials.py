"""Application credentials platform for Zoho Books."""

from __future__ import annotations

from homeassistant.components.application_credentials import (
    AuthorizationServer,
    ClientCredential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow

from .auth import ZohoOAuth2Implementation, get_region_config
from .const import DEFAULT_REGION, ZOHO_CONSOLE_URL


async def async_get_authorization_server(hass: HomeAssistant) -> AuthorizationServer:
    """Return default Zoho OAuth 2.0 authorization server."""
    default_region = get_region_config(DEFAULT_REGION)
    return AuthorizationServer(
        authorize_url=default_region.authorize_url,
        token_url=default_region.token_url,
    )


async def async_get_auth_implementation(
    hass: HomeAssistant,
    auth_domain: str,
    credential: ClientCredential,
) -> config_entry_oauth2_flow.AbstractOAuth2Implementation:
    """Return regional-aware Zoho OAuth 2.0 implementation."""
    return ZohoOAuth2Implementation(
        hass,
        auth_domain,
        credential.client_id,
        credential.client_secret,
        name=credential.name,
    )


async def async_get_description_placeholders(hass: HomeAssistant) -> dict[str, str]:
    """Return placeholders for the Application Credentials setup dialog."""
    return {
        "console_url": ZOHO_CONSOLE_URL,
        "redirect_url": "https://my.home-assistant.io/redirect/oauth",
    }
