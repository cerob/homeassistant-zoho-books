"""Tests for Zoho Books OAuth 2.0 and Self-Client authentication helpers."""

from __future__ import annotations

import time

from homeassistant.components.application_credentials import ClientCredential
from homeassistant.const import CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestReauthError,
    OAuth2TokenRequestTransientError,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.zoho_books.application_credentials import (
    async_get_auth_implementation,
    async_get_authorization_server,
    async_get_description_placeholders,
)
from custom_components.zoho_books.auth import (
    SelfClientZohoAuth,
    StaticTokenZohoAuth,
    ZohoOAuth2Implementation,
    async_bootstrap_self_client_token,
    get_region_config,
)
from custom_components.zoho_books.const import (
    CREDENTIAL_KIND_GRANT_CODE,
    CREDENTIAL_KIND_REFRESH_TOKEN,
    DOMAIN,
)
from custom_components.zoho_books.exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
    ZohoBooksRateLimitError,
)


async def test_region_mapping_includes_canada_cloud_and_fallback() -> None:
    """Verify regional server mapping and fallback behavior."""
    ca_cfg = get_region_config("ca")
    assert ca_cfg.accounts_url == "https://accounts.zohocloud.ca"
    assert ca_cfg.api_domain == "https://www.zohoapis.ca"
    assert ca_cfg.token_url == "https://accounts.zohocloud.ca/oauth/v2/token"

    fallback = get_region_config("unknown_dc")
    assert fallback.code == "us"


async def test_bootstrap_self_client_grant_code_and_refresh_token(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Exchange a grant code and validate a refresh token across regions."""
    session = async_get_clientsession(hass)

    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        json={
            "access_token": "minted_access",
            "refresh_token": "minted_refresh",
            "api_domain": "https://www.zohoapis.eu/",
            "expires_in": 3600,
        },
    )
    token = await async_bootstrap_self_client_token(
        session,
        client_id=" 1000.ABC ",
        client_secret=" secret ",
        credential_kind=CREDENTIAL_KIND_GRANT_CODE,
        credential_value=" 1000.CODE ",
        region="eu",
    )
    assert token["access_token"] == "minted_access"
    assert token["refresh_token"] == "minted_refresh"
    assert token["api_domain"] == "https://www.zohoapis.eu"
    assert token["accounts_url"] == "https://accounts.zoho.eu"
    assert token["region"] == "eu"

    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.in/oauth/v2/token",
        json={
            "access_token": "refreshed_access",
            "expires_in": "3600",
        },
    )
    refreshed = await async_bootstrap_self_client_token(
        session,
        client_id="1000.ABC",
        client_secret="secret",
        credential_kind=CREDENTIAL_KIND_REFRESH_TOKEN,
        credential_value="existing_refresh_tok",
        region="in",
    )
    assert refreshed["access_token"] == "refreshed_access"
    assert refreshed["refresh_token"] == "existing_refresh_tok"
    assert refreshed["api_domain"] == "https://www.zohoapis.in"


@pytest.mark.parametrize(
    ("status", "payload", "expected_exc"),
    [
        (200, {"error": "invalid_code"}, ZohoBooksAuthError),
        (401, {"error": "invalid_client"}, ZohoBooksAuthError),
        (429, {"error": "rate_limit"}, ZohoBooksRateLimitError),
        (502, {"error": "bad_gateway"}, ZohoBooksConnectionError),
        (200, {"token_type": "Bearer"}, ZohoBooksConnectionError),
    ],
)
async def test_bootstrap_self_client_error_mapping(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    payload: dict[str, str],
    expected_exc: type[Exception],
) -> None:
    """Verify HTTP and HTTP-200 JSON OAuth errors map to specific exceptions."""
    session = async_get_clientsession(hass)
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        status=status,
        json=payload,
    )

    with pytest.raises(expected_exc):
        await async_bootstrap_self_client_token(
            session,
            client_id="1000.ID",
            client_secret="secret",
            credential_kind=CREDENTIAL_KIND_GRANT_CODE,
            credential_value="bad_code",
            region="us",
        )


async def test_self_client_runtime_auth_caches_and_refreshes_token(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
) -> None:
    """Ensure SelfClientZohoAuth reuses valid tokens and persists refreshed ones."""
    self_client_entry.add_to_hass(hass)
    session = async_get_clientsession(hass)
    auth = SelfClientZohoAuth(hass, self_client_entry, session)

    cached = await auth.async_get_access_token()
    assert cached == "valid_access_token_123"
    assert aioclient_mock.call_count == 0

    expired_token = {**self_client_entry.data[CONF_TOKEN], "expires_at": time.time() - 10}
    hass.config_entries.async_update_entry(
        self_client_entry,
        data={**self_client_entry.data, CONF_TOKEN: expired_token},
    )

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "rotated_access_token_789",
            "expires_in": 3600,
            "api_domain": "https://www.zohoapis.com",
        },
    )
    rotated = await auth.async_get_access_token()
    assert rotated == "rotated_access_token_789"
    assert self_client_entry.data[CONF_TOKEN]["access_token"] == "rotated_access_token_789"


async def test_zoho_oauth2_implementation_regional_resolve_and_refresh(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify ZohoOAuth2Implementation resolves and refreshes against regional DCs."""
    impl = ZohoOAuth2Implementation(
        hass,
        DOMAIN,
        "1000.CLIENTID1234",
        "secret",
        name="My Zoho App",
    ).with_region("uk")

    assert impl.name == "My Zoho App"
    assert impl.service_domain == DOMAIN
    assert impl.extra_authorize_data["access_type"] == "offline"
    assert impl.extra_authorize_data["prompt"] == "consent"

    aioclient_mock.post(
        "https://accounts.zoho.uk/oauth/v2/token",
        json={
            "access_token": "uk_access_1",
            "refresh_token": "uk_refresh_1",
            "expires_in": 3600,
        },
    )
    resolved = await impl.async_resolve_external_data(
        {
            "code": "uk_auth_code",
            "state": {"redirect_uri": "https://my.home-assistant.io/redirect/oauth"},
        }
    )
    assert resolved["region"] == "uk"
    assert resolved["accounts_url"] == "https://accounts.zoho.uk"
    assert resolved["api_domain"] == "https://www.zohoapis.uk"

    # Even a default-region implementation refreshes against token['accounts_url']
    default_impl = ZohoOAuth2Implementation(hass, DOMAIN, "1000.CLIENTID1234", "secret")
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.uk/oauth/v2/token",
        json={"access_token": "uk_access_2", "expires_in": 3600},
    )
    refreshed = await default_impl.async_refresh_token(resolved)
    assert refreshed["access_token"] == "uk_access_2"
    assert refreshed["refresh_token"] == "uk_refresh_1"


async def test_zoho_oauth2_implementation_error_handling(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify HTTP-200 error payloads and 5xx responses raise HA OAuth2 exceptions."""
    impl = ZohoOAuth2Implementation(hass, DOMAIN, "1000.CLIENTID", "secret")

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        status=200,
        json={"error": "invalid_client"},
    )
    with pytest.raises(OAuth2TokenRequestReauthError):
        await impl.async_refresh_token({"refresh_token": "bad_tok"})

    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        status=503,
        json={"error": "unavailable"},
    )
    with pytest.raises(OAuth2TokenRequestTransientError):
        await impl.async_refresh_token({"refresh_token": "tok"})

    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        status=200,
        json={"access_token": "no_refresh_included", "expires_in": 3600},
    )
    with pytest.raises(OAuth2TokenRequestConnectionError):
        await impl.async_resolve_external_data(
            {"code": "c", "state": {"redirect_uri": "https://example.com"}}
        )


async def test_application_credentials_platform_helpers(hass: HomeAssistant) -> None:
    """Test application_credentials platform functions."""
    server = await async_get_authorization_server(hass)
    assert server.authorize_url == "https://accounts.zoho.com/oauth/v2/auth"
    assert server.token_url == "https://accounts.zoho.com/oauth/v2/token"

    impl = await async_get_auth_implementation(
        hass,
        DOMAIN,
        ClientCredential(client_id="1000.APPCRED", client_secret="sec", name="Zoho Cred"),
    )
    assert isinstance(impl, ZohoOAuth2Implementation)
    assert impl.name == "Zoho Cred"

    placeholders = await async_get_description_placeholders(hass)
    assert "api-console.zoho.com" in placeholders["console_url"]


async def test_static_token_auth_rejects_force_refresh() -> None:
    """Verify StaticTokenZohoAuth returns token once and fails on forced refresh."""
    static_auth = StaticTokenZohoAuth("tok_abc", "https://www.zohoapis.com/")
    assert static_auth.api_domain == "https://www.zohoapis.com"
    assert await static_auth.async_get_access_token() == "tok_abc"

    with pytest.raises(ZohoBooksAuthError):
        await static_auth.async_get_access_token(force_refresh=True)
