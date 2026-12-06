"""Tests for Zoho Books setup, coordinator isolation, sensors, and diagnostics."""

from __future__ import annotations

from homeassistant.components.application_credentials import (
    ClientCredential,
    async_import_client_credential,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.zoho_books.const import CONF_ENABLED_MODULES, DOMAIN, MODULE_INVOICES
from custom_components.zoho_books.diagnostics import async_get_config_entry_diagnostics

from .conftest import (
    API_ROOT_EU,
    API_ROOT_US,
    ORG_ID,
    mock_all_module_endpoints,
    sample_organization_payload,
)


async def test_full_setup_sensors_dynamic_accounts_and_unload(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
) -> None:
    """Verify organization sensors, dynamic bank account discovery, and clean unload."""
    mock_all_module_endpoints(aioclient_mock)
    self_client_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(self_client_entry.entry_id)
    await hass.async_block_till_done()
    assert self_client_entry.state is ConfigEntryState.LOADED

    # 1000.50 USD + (200 EUR * 1.10 = 220.00 USD) = 1220.50 USD
    receivables = hass.states.get("sensor.zillium_inc_outstanding_receivables")
    assert receivables is not None
    assert receivables.state == "1220.50"
    assert receivables.attributes["unit_of_measurement"] == "USD"
    assert receivables.attributes["device_class"] == "monetary"
    assert receivables.attributes["state_class"] == "total"
    assert receivables.attributes["unpaid_invoices_count"] == 2

    overdue_rec = hass.states.get("sensor.zillium_inc_overdue_receivables")
    assert overdue_rec is not None
    assert overdue_rec.state == "1000.50"

    # Deduplicated bills: 450.25 + 150.00 = 600.25 across 2 bills
    payables = hass.states.get("sensor.zillium_inc_outstanding_payables")
    assert payables is not None
    assert payables.state == "600.25"
    assert payables.attributes["open_bills_count"] == 2

    overdue_bills = hass.states.get("sensor.zillium_inc_overdue_bills")
    assert overdue_bills is not None
    assert overdue_bills.state == "1"

    # Cash balance counts bank/cash accounts (Operating Checking: 15420.75), not credit_card
    cash = hass.states.get("sensor.zillium_inc_total_cash_balance")
    assert cash is not None
    assert cash.state == "15420.75"

    uncat = hass.states.get("sensor.zillium_inc_uncategorized_transactions")
    assert uncat is not None
    assert uncat.state == "4"

    expenses = hass.states.get("sensor.zillium_inc_expenses_this_month")
    assert expenses is not None
    assert expenses.state == "240.50"
    assert expenses.attributes.get("last_reset") is not None

    # Per-account sub-device sensors
    checking = hass.states.get("sensor.operating_checking_balance")
    assert checking is not None
    assert checking.state == "15420.75"
    assert checking.attributes["unit_of_measurement"] == "USD"
    assert checking.attributes["masked_account_number"] == "****9823"
    assert "80000009823" not in str(checking.attributes)

    card = hass.states.get("sensor.corporate_card_balance")
    assert card is not None
    assert card.state == "820.00"
    assert card.attributes["unit_of_measurement"] == "EUR"
    assert card.attributes["base_currency_balance"] == "902.00"

    # Verify parent-child device linkage via via_device_id
    dev_reg = dr.async_get(hass)
    org_dev = dev_reg.async_get_device_by_identifier((DOMAIN, ORG_ID), self_client_entry.entry_id)
    acct_dev = dev_reg.async_get_device_by_identifier(
        (DOMAIN, f"{ORG_ID}_5001"), self_client_entry.entry_id
    )
    assert org_dev is not None
    assert acct_dev is not None
    assert acct_dev.via_device_id == org_dev.id

    # Verify disabled-by-default entities are registered in entity registry
    ent_reg = er.async_get(hass)
    draft_entry = ent_reg.async_get("sensor.zillium_inc_draft_invoices")
    assert draft_entry is not None
    assert draft_entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION

    # Simulate a brand-new bank account appearing on next coordinator refresh
    aioclient_mock.clear_requests()
    mock_all_module_endpoints(aioclient_mock)
    # Override /bankaccounts with an additional savings account
    aioclient_mock.clear_requests()
    mock_all_module_endpoints(aioclient_mock)
    # Replace bankaccounts mock by clearing and mocking with 3 accounts
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={"code": 0, "organizations": [sample_organization_payload()]},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        json={"code": 0, "invoices": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/bills",
        json={"code": 0, "bills": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/expenses",
        json={"code": 0, "expenses": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/contacts",
        json={"code": 0, "contacts": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/bankaccounts",
        json={
            "code": 0,
            "bankaccounts": [
                {
                    "account_id": "5001",
                    "account_name": "Operating Checking",
                    "account_type": "bank",
                    "currency_code": "USD",
                    "balance": 15420.75,
                    "bcy_balance": 15420.75,
                    "bank_balance": 15420.75,
                    "uncategorized_transactions": 0,
                    "is_active": True,
                },
                {
                    "account_id": "5099",
                    "account_name": "Tax Reserve Savings",
                    "account_type": "bank",
                    "currency_code": "USD",
                    "balance": 5000.00,
                    "bcy_balance": 5000.00,
                    "bank_balance": 5000.00,
                    "uncategorized_transactions": 0,
                    "is_active": True,
                },
            ],
            "page_context": {"has_more_page": False},
        },
    )

    await self_client_entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    new_savings = hass.states.get("sensor.tax_reserve_savings_balance")
    assert new_savings is not None
    assert new_savings.state == "5000.00"

    assert await hass.config_entries.async_unload(self_client_entry.entry_id)
    await hass.async_block_till_done()
    reloaded_entry = hass.config_entries.async_get_entry(self_client_entry.entry_id)
    assert reloaded_entry is not None
    assert reloaded_entry.state is ConfigEntryState.NOT_LOADED


async def test_scope_isolation_keeps_authorized_modules_online(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
) -> None:
    """When one module returns ZohoBooksScopeError, other modules still succeed."""
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        json={"code": 0, "organizations": [sample_organization_payload()]},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        json={
            "code": 0,
            "invoices": [{"invoice_id": "1", "status": "sent", "balance": 250}],
            "page_context": {"has_more_page": False},
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/bills",
        status=403,
        json={"code": 57, "message": "You are not authorized to perform this operation"},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/bankaccounts",
        json={"code": 0, "bankaccounts": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/expenses",
        json={"code": 0, "expenses": [], "page_context": {"has_more_page": False}},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/contacts",
        json={"code": 0, "contacts": [], "page_context": {"has_more_page": False}},
    )

    self_client_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(self_client_entry.entry_id)
    await hass.async_block_till_done()

    inv_state = hass.states.get("sensor.zillium_inc_unpaid_invoices")
    assert inv_state is not None
    assert inv_state.state == "1"

    bill_state = hass.states.get("sensor.zillium_inc_outstanding_payables")
    assert bill_state is not None
    assert bill_state.state == STATE_UNAVAILABLE


async def test_oauth2_entry_setup_and_diagnostics_redaction(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    oauth2_entry: MockConfigEntry,
) -> None:
    """Set up an OAuth2 entry and verify sensitive fields are redacted in diagnostics."""
    assert await async_setup_component(hass, "application_credentials", {})
    await hass.async_block_till_done()
    await async_import_client_credential(
        hass,
        DOMAIN,
        ClientCredential("1000.EUCLIENT", "eu_secret", name="Zoho EU"),
    )

    mock_all_module_endpoints(aioclient_mock, api_root=API_ROOT_EU)
    oauth2_entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(oauth2_entry.entry_id)
    await hass.async_block_till_done()
    assert oauth2_entry.state is ConfigEntryState.LOADED

    diag = await async_get_config_entry_diagnostics(hass, oauth2_entry)
    serialized = str(diag)

    assert "oauth_eu_access_token" not in serialized
    assert "oauth_eu_refresh_token" not in serialized
    assert "finance@zillium.example" not in serialized
    assert "80000009823" not in serialized
    assert diag["snapshot"]["organization"]["email"] == "**REDACTED**"
    assert diag["coordinator"]["last_update_success"] is True


@pytest.mark.parametrize(
    ("status", "payload", "expected_state"),
    [
        (401, {"code": 14, "message": "Invalid AuthToken"}, ConfigEntryState.SETUP_ERROR),
        (429, {"code": 45, "message": "Rate limit exceeded"}, ConfigEntryState.SETUP_RETRY),
        (503, {"code": 5, "message": "Service down"}, ConfigEntryState.SETUP_RETRY),
    ],
)
async def test_setup_failure_modes_trigger_reauth_or_retry(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    self_client_entry: MockConfigEntry,
    status: int,
    payload: dict[str, object],
    expected_state: ConfigEntryState,
) -> None:
    """Verify 401 triggers SETUP_ERROR (reauth) while 429/503 trigger SETUP_RETRY."""
    aioclient_mock.post(
        "https://accounts.zoho.com/oauth/v2/token",
        json={
            "access_token": "still_bad_token",
            "refresh_token": "permanent_refresh_token_456",
            "expires_in": 3600,
        },
    )
    aioclient_mock.get(f"{API_ROOT_US}/organizations", status=status, json=payload)
    aioclient_mock.get(f"{API_ROOT_US}/organizations", status=status, json=payload)

    self_client_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(self_client_entry.entry_id)
    await hass.async_block_till_done()

    assert self_client_entry.state is expected_state


async def test_coordinator_disabled_modules_org_fallback_and_collector_rate_limit(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Test disabled modules option, cached org fallback, and collector-level 429."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ORG_ID,
        title="Zillium Inc",
        data={
            "auth_mode": "self_client",
            "region": "us",
            "client_id": "1000.ID",
            "client_secret": "sec",
            "organization_id": ORG_ID,
            "organization_name": "Zillium Inc",
            "currency_code": "USD",
            "token": {
                "access_token": "tok",
                "refresh_token": "ref",
                "expires_in": 3600,
                "expires_at": 9999999999,
                "api_domain": "https://www.zohoapis.com",
                "accounts_url": "https://accounts.zoho.com",
                "region": "us",
            },
        },
        options={CONF_ENABLED_MODULES: [MODULE_INVOICES]},
    )
    entry.add_to_hass(hass)

    # /organizations lacks settings scope (403), so coordinator falls back to stored entry info
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        status=403,
        json={"code": 57, "message": "Forbidden"},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        json={
            "code": 0,
            "invoices": [{"invoice_id": "1", "status": "sent", "balance": 99}],
            "page_context": {"has_more_page": False},
        },
    )

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    inv_state = hass.states.get("sensor.zillium_inc_outstanding_receivables")
    assert inv_state is not None
    assert inv_state.state == "99.00"
    # Disabled modules do not register entities at all
    assert hass.states.get("sensor.zillium_inc_outstanding_payables") is None

    # Next refresh hits 429 on /invoices, marking entities unavailable
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        status=403,
        json={"code": 57, "message": "Forbidden"},
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        status=429,
        json={"code": 45, "message": "Rate limit exceeded"},
    )
    await entry.runtime_data.coordinator.async_refresh()
    await hass.async_block_till_done()

    inv_after = hass.states.get("sensor.zillium_inc_outstanding_receivables")
    assert inv_after is not None
    assert inv_after.state == STATE_UNAVAILABLE
