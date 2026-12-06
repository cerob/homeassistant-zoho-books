"""Tests for Zoho Books ConfigFlow, OAuth2 redirect, Reauth, OptionsFlow, and translations."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.components.application_credentials import (
    ClientCredential,
    async_import_client_credential,
)
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.zoho_books.const import (
    AUTH_MODE_OAUTH2,
    AUTH_MODE_SELF_CLIENT,
    CONF_AUTH_MODE,
    CONF_CREDENTIAL_VALUE,
    CONF_ENABLED_MODULES,
    CONF_GRANT_TYPE_CHOICE,
    CONF_ORGANIZATION_ID,
    CONF_REGION,
    CONF_SCAN_INTERVAL_MINUTES,
    CREDENTIAL_KIND_GRANT_CODE,
    DOMAIN,
    MODULE_BANKING,
    MODULE_INVOICES,
)
from custom_components.zoho_books.sensor import BANK_ACCOUNT_SENSORS, ORGANIZATION_SENSORS

from .conftest import (
    API_ROOT_EU,
    API_ROOT_US,
    ORG_ID,
    ORG_ID_SECOND,
    sample_organization_payload,
)


async def test_self_client_flow_single_organization(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Complete Self-Client setup when account has one organization."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "user"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": "self_client"},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "self_client"

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "tok_access",
            "refresh_token": "tok_refresh",
            "api_domain": "https://www.zohoapis.com",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={
            "code": 0,
            "organizations": [sample_organization_payload()],
        },
    )

    with patch(
        "custom_components.zoho_books.async_setup_entry",
        return_value=True,
    ) as mock_setup:
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_REGION: "us",
                CONF_CLIENT_ID: "1000.CLIENT",
                CONF_CLIENT_SECRET: "secret_val",
                CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
                CONF_CREDENTIAL_VALUE: "1000.GRANTCODE",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Zillium Inc"
    assert result["data"][CONF_AUTH_MODE] == AUTH_MODE_SELF_CLIENT
    assert result["data"][CONF_ORGANIZATION_ID] == ORG_ID
    assert mock_setup.called


async def test_self_client_flow_multi_organization_and_duplicate_abort(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
) -> None:
    """Show organization selector when multiple orgs exist and block duplicates."""
    self_client_entry.add_to_hass(hass)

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
            "access_token": "tok_access",
            "refresh_token": "tok_refresh",
            "api_domain": "https://www.zohoapis.com",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={
            "code": 0,
            "organizations": [
                sample_organization_payload(org_id=ORG_ID, name="Zillium Inc", is_default=False),
                sample_organization_payload(
                    org_id=ORG_ID_SECOND,
                    name="Zillium Europe",
                    currency_code="EUR",
                    is_default=True,
                ),
            ],
        },
    )

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_REGION: "us",
            CONF_CLIENT_ID: "1000.CLIENT",
            CONF_CLIENT_SECRET: "secret_val",
            CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
            CONF_CREDENTIAL_VALUE: "1000.GRANTCODE",
        },
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "organization"

    # Picking already-configured ORG_ID aborts cleanly
    dup_result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_ORGANIZATION_ID: ORG_ID},
    )
    assert dup_result["type"] is FlowResultType.ABORT
    assert dup_result["reason"] == "already_configured"


async def test_self_client_flow_recovers_from_form_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify invalid_auth, rate_limited, and cannot_connect surface on form and recover."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": "self_client"},
    )

    form_input = {
        CONF_REGION: "us",
        CONF_CLIENT_ID: "1000.CLIENT",
        CONF_CLIENT_SECRET: "secret_val",
        CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
        CONF_CREDENTIAL_VALUE: "1000.BAD",
    }

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        status=200,
        json={"error": "invalid_code"},
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], form_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}

    aioclient_mock.clear_requests()
    aioclient_mock.post("https://accounts.zoho.com/oauth/v2/token", status=429, json={})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], form_input)
    assert result["errors"] == {"base": "rate_limited"}

    aioclient_mock.clear_requests()
    aioclient_mock.post("https://accounts.zoho.com/oauth/v2/token", status=503, json={})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], form_input)
    assert result["errors"] == {"base": "cannot_connect"}


async def test_oauth2_browser_flow_in_eu_region(
    hass: HomeAssistant,
    hass_client_no_auth: ClientSessionGenerator,
    aioclient_mock: AiohttpClientMocker,
    current_request_with_host: None,
) -> None:
    """Test full browser OAuth 2.0 flow with Application Credentials in EU region."""
    del current_request_with_host
    assert await async_setup_component(hass, "application_credentials", {})
    await hass.async_block_till_done()

    await async_import_client_credential(
        hass,
        DOMAIN,
        ClientCredential("1000.EUCLIENT", "eu_secret", name="Zoho EU Cred"),
    )

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_USER},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"next_step_id": "oauth2_region"},
    )
    assert result["step_id"] == "oauth2_region"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_REGION: "eu"},
    )
    assert result["type"] is FlowResultType.EXTERNAL_STEP
    assert result["url"].startswith("https://accounts.zoho.eu/oauth/v2/auth?")
    assert "access_type=offline" in result["url"]
    assert "prompt=consent" in result["url"]

    state = config_entry_oauth2_flow._encode_jwt(
        hass,
        {
            "flow_id": result["flow_id"],
            "redirect_uri": "https://example.com/auth/external/callback",
        },
    )
    client = await hass_client_no_auth()
    resp = await client.get(f"/auth/external/callback?code=eu_code_123&state={state}")
    assert resp.status == 200

    aioclient_mock.post(
        "https://accounts.zoho.eu/oauth/v2/token",
        json={
            "access_token": "eu_access_tok",
            "refresh_token": "eu_refresh_tok",
            "api_domain": "https://www.zohoapis.eu",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_EU}/organizations",
        json={
            "code": 0,
            "organizations": [
                sample_organization_payload(org_id=ORG_ID, name="Zillium GmbH", currency_code="EUR")
            ],
        },
    )

    with patch(
        "custom_components.zoho_books.async_setup_entry",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"])
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Zillium GmbH"
    assert result["data"][CONF_AUTH_MODE] == AUTH_MODE_OAUTH2
    assert result["data"][CONF_REGION] == "eu"


async def test_reauth_flow_self_client_success_and_wrong_account(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
) -> None:
    """Verify Self-Client reauth updates credentials and rejects wrong organization."""
    self_client_entry.add_to_hass(hass)

    result = await self_client_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "self_client"

    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "new_access_tok",
            "refresh_token": "new_refresh_tok",
            "api_domain": "https://www.zohoapis.com",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={
            "code": 0,
            "organizations": [sample_organization_payload(org_id=ORG_ID)],
        },
    )

    with patch("custom_components.zoho_books.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                CONF_REGION: "us",
                CONF_CLIENT_ID: "1000.SELFCLIENTID",
                CONF_CLIENT_SECRET: "updated_secret",
                CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
                CONF_CREDENTIAL_VALUE: "1000.NEWCODE",
            },
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert self_client_entry.data[CONF_CLIENT_SECRET] == "updated_secret"

    # Reauth with an account that does not contain ORG_ID aborts with wrong_account
    result2 = await self_client_entry.start_reauth_flow(hass)
    aioclient_mock.clear_requests()
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "other_tok",
            "refresh_token": "other_ref",
            "api_domain": "https://www.zohoapis.com",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={
            "code": 0,
            "organizations": [sample_organization_payload(org_id=ORG_ID_SECOND)],
        },
    )
    result2 = await hass.config_entries.flow.async_configure(
        result2["flow_id"],
        {
            CONF_REGION: "us",
            CONF_CLIENT_ID: "1000.OTHER",
            CONF_CLIENT_SECRET: "sec",
            CONF_GRANT_TYPE_CHOICE: CREDENTIAL_KIND_GRANT_CODE,
            CONF_CREDENTIAL_VALUE: "1000.OTHERCODE",
        },
    )
    assert result2["type"] is FlowResultType.ABORT
    assert result2["reason"] == "wrong_account"


async def test_options_flow_updates_interval_and_validates_modules(
    hass: HomeAssistant,
    self_client_entry: MockConfigEntry,
) -> None:
    """Verify OptionsFlow validates non-empty modules and saves updated options."""
    self_client_entry.add_to_hass(hass)

    with patch("custom_components.zoho_books.async_setup_entry", return_value=True):
        await hass.config_entries.async_setup(self_client_entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(self_client_entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        assert result["step_id"] == "init"

        invalid = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_SCAN_INTERVAL_MINUTES: 60,
                CONF_ENABLED_MODULES: [],
            },
        )
        assert invalid["type"] is FlowResultType.FORM
        assert invalid["errors"] == {CONF_ENABLED_MODULES: "no_modules_selected"}

        valid = await hass.config_entries.options.async_configure(
            invalid["flow_id"],
            {
                CONF_SCAN_INTERVAL_MINUTES: 60,
                CONF_ENABLED_MODULES: [MODULE_INVOICES, MODULE_BANKING],
            },
        )
        await hass.async_block_till_done()

    assert valid["type"] is FlowResultType.CREATE_ENTRY
    assert self_client_entry.options[CONF_SCAN_INTERVAL_MINUTES] == 60
    assert self_client_entry.options[CONF_ENABLED_MODULES] == [
        MODULE_INVOICES,
        MODULE_BANKING,
    ]


def test_translations_and_icons_parity() -> None:
    """Ensure strings.json matches en.json and every sensor has a valid icon and name."""
    comp_dir = Path("custom_components/zoho_books")
    strings = json.loads((comp_dir / "strings.json").read_text(encoding="utf-8"))
    en_json = json.loads((comp_dir / "translations/en.json").read_text(encoding="utf-8"))
    icons = json.loads((comp_dir / "icons.json").read_text(encoding="utf-8"))

    assert strings == en_json

    sensor_strings = strings["entity"]["sensor"]
    sensor_icons = icons["entity"]["sensor"]

    for desc in (*ORGANIZATION_SENSORS, *BANK_ACCOUNT_SENSORS):
        assert desc.translation_key in sensor_strings
        assert desc.translation_key in sensor_icons
        icon_val = sensor_icons[desc.translation_key]["default"]
        assert icon_val.startswith("mdi:")
        assert icon_val == icon_val.lower()
