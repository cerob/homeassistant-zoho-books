"""Unit tests for collectors, Decimal helpers, OAuth2SessionAuth, and discovery edge cases."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import patch

from aiohttp import ClientConnectionError
from homeassistant.components.application_credentials import (
    ClientCredential,
    async_import_client_credential,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.zoho_books.auth import (
    OAuth2SessionZohoAuth,
    SelfClientZohoAuth,
    ZohoOAuth2Implementation,
    async_bootstrap_self_client_token,
)
from custom_components.zoho_books.collectors import (
    _is_overdue,
    mask_account_number,
    parse_decimal,
    quantize_currency,
    to_base_currency,
)
from custom_components.zoho_books.const import (
    CONF_CREDENTIAL_VALUE,
    CONF_GRANT_TYPE_CHOICE,
    CONF_REGION,
    CREDENTIAL_KIND_GRANT_CODE,
    DOMAIN,
)
from custom_components.zoho_books.exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
)
from custom_components.zoho_books.models import OrganizationSummary, ZohoBooksSnapshot

from .conftest import API_ROOT_EU, API_ROOT_US, ORG_ID, sample_organization_payload


def test_decimal_and_masking_helpers() -> None:
    """Verify parse_decimal, quantize_currency, to_base_currency, and masking edge cases."""
    assert parse_decimal(None) == Decimal("0")
    assert parse_decimal(True) == Decimal("0")
    assert parse_decimal(Decimal("12.34")) == Decimal("12.34")
    assert parse_decimal(42) == Decimal("42")
    assert parse_decimal(19.95) == Decimal("19.95")
    assert parse_decimal("  105.50 ") == Decimal("105.50")
    assert parse_decimal("   ") == Decimal("0")
    assert parse_decimal("not-a-number", default=Decimal("1")) == Decimal("1")
    assert parse_decimal(["invalid"], default=Decimal("2")) == Decimal("2")

    assert quantize_currency(Decimal("10.555"), 2) == Decimal("10.56")
    assert quantize_currency(Decimal("10.6"), 0) == Decimal("11")

    org = OrganizationSummary.from_api(
        {
            "organization_id": "1",
            "name": "Org",
            "currency_code": "USD",
            "price_precision": "bad_int",
        }
    )
    assert org.price_precision == 2

    # Prefer bcy_field when present
    assert to_base_currency(
        {"balance": 100, "bcy_balance": "125.40", "currency_code": "EUR"},
        amount_field="balance",
        bcy_field="bcy_balance",
        organization=org,
    ) == Decimal("125.40")

    # Masking
    assert mask_account_number(None) is None
    assert mask_account_number("   ") is None
    assert mask_account_number("4111") == "****4111"
    assert mask_account_number("123456789") == "****6789"

    # Overdue date check
    assert _is_overdue({"status": "sent", "due_date": "2020-01-01"}, "2026-11-23") is True
    assert _is_overdue({"status": "sent", "due_date": "2026-13-99"}, "2026-11-23") is False
    assert _is_overdue({"status": "sent", "due_date": ""}, "2026-11-23") is False

    now = datetime(2026, 11, 23, tzinfo=UTC)
    snap = ZohoBooksSnapshot(organization=org, fetched_at=now, month_start=now)
    assert snap.get_section("missing", OrganizationSummary) is None
    assert snap.contacts is None
    assert snap.expenses is None


async def test_oauth2_session_auth_force_refresh_and_error_mapping(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    oauth2_entry: MockConfigEntry,
) -> None:
    """Verify OAuth2SessionZohoAuth handles forced refresh, reauth, and transient errors."""
    oauth2_entry.add_to_hass(hass)
    impl = ZohoOAuth2Implementation(hass, DOMAIN, "1000.ID", "secret").with_region("eu")
    oauth_session = config_entry_oauth2_flow.OAuth2Session(hass, oauth2_entry, impl)
    auth = OAuth2SessionZohoAuth(oauth_session, fallback_region="eu")

    assert auth.api_domain == "https://www.zohoapis.eu"

    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        json={"access_token": "forced_new_tok", "expires_in": 3600},
    )
    tok = await auth.async_get_access_token(force_refresh=True)
    assert tok == "forced_new_tok"

    # Reauth failure maps to ZohoBooksAuthError
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        status=401,
        json={"error": "invalid_client"},
    )
    with pytest.raises(ZohoBooksAuthError):
        await auth.async_get_access_token(force_refresh=True)

    # Transient failure maps to ZohoBooksConnectionError
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        status=503,
        json={"error": "down"},
    )
    with pytest.raises(ZohoBooksConnectionError):
        await auth.async_get_access_token(force_refresh=True)


async def test_self_client_missing_credentials_and_network_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify missing Self-Client fields and transport errors raise expected exceptions."""
    session = async_get_clientsession(hass)
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        exc=ClientConnectionError("offline"),
    )
    with pytest.raises(ZohoBooksConnectionError):
        await async_bootstrap_self_client_token(
            session,
            client_id="id",
            client_secret="sec",
            credential_kind=CREDENTIAL_KIND_GRANT_CODE,
            credential_value="code",
            region="us",
        )

    broken_entry = MockConfigEntry(domain=DOMAIN, data={CONF_TOKEN: {}})
    broken_entry.add_to_hass(hass)
    broken_auth = SelfClientZohoAuth(hass, broken_entry, session)
    with pytest.raises(ZohoBooksAuthError):
        await broken_auth.async_get_access_token()


@pytest.mark.parametrize(
    ("org_status", "org_payload", "expected_reason"),
    [
        (403, {"code": 57, "message": "Forbidden"}, "missing_settings_scope"),
        (200, {"code": 0, "organizations": []}, "no_organizations"),
        (500, {"code": 5, "message": "Down"}, "cannot_connect"),
    ],
)
async def test_config_flow_organization_discovery_abort_reasons(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    org_status: int,
    org_payload: dict[str, object],
    expected_reason: str,
) -> None:
    """Verify organization discovery errors map to clean abort reasons."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": "self_client"},
    )

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "tok",
            "refresh_token": "ref",
            "api_domain": "https://www.zohoapis.com",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        status=org_status,
        json=org_payload,
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_REGION: "us",
            CONF_CLIENT_ID: "1000.ID",
            CONF_CLIENT_SECRET: "sec",
            CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
            CONF_CREDENTIAL_VALUE: "code",
        },
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == expected_reason


async def test_oauth2_reauth_flow(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    current_request_with_host: None,
    oauth2_entry: MockConfigEntry,
) -> None:
    """Verify OAuth 2.0 reauthentication flow updates token and reloads entry."""
    del current_request_with_host
    assert await async_setup_component(hass, "application_credentials", {})
    await hass.async_block_till_done()
    await async_import_client_credential(
        hass,
        DOMAIN,
        ClientCredential("1000.EUCLIENT", "eu_secret", name="Zoho EU"),
    )

    oauth2_entry.add_to_hass(hass)
    result = await oauth2_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert result["url"].startswith("https://accounts.zoho.eu/oauth/v2/auth?")

    state = config_entry_oauth2_flow._encode_jwt(
        hass,
        {
            "flow_id": result["flow_id"],
            "redirect_uri": "https://example.com/auth/external/callback",
        },
    )
    client = await hass_client_no_auth()
    await client.get(f"/auth/external/callback?code=reauth_code&state={state}")

    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        json={
            "access_token": "fresh_eu_access",
            "refresh_token": "fresh_eu_refresh",
            "api_domain": "https://www.zohoapis.eu",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_EU}/organizations",
        json={"code": 0, "organizations": [sample_organization_payload(org_id=ORG_ID)]},
    )

    with patch("custom_components.zoho_books.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert oauth2_entry.data[CONF_TOKEN]["access_token"] == "fresh_eu_access"
