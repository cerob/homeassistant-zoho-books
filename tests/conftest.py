"""Shared fixtures and sample Zoho Books v3 payloads for tests."""

from __future__ import annotations

import time
from typing import Any

from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_TOKEN
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.zoho_books.const import (
    AUTH_MODE_OAUTH2,
    AUTH_MODE_SELF_CLIENT,
    CONF_AUTH_MODE,
    CONF_CURRENCY_CODE,
    CONF_ORGANIZATION_ID,
    CONF_ORGANIZATION_NAME,
    CONF_REGION,
    DOMAIN,
)

ORG_ID = "10229182"
ORG_ID_SECOND = "90441122"
API_ROOT_US = "https://www.zohoapis.com/books/v3"
API_ROOT_EU = "https://www.zohoapis.eu/books/v3"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> None:
    """Enable loading custom_components in Home Assistant test harness."""
    del enable_custom_integrations


def sample_organization_payload(
    *,
    org_id: str = ORG_ID,
    name: str = "Zillium Inc",
    currency_code: str = "USD",
    is_default: bool = True,
) -> dict[str, Any]:
    """Return a realistic Zoho Books organization dictionary."""
    return {
        "organization_id": org_id,
        "name": name,
        "contact_name": "Alex Rivera",
        "email": "finance@zillium.example",
        "is_default_org": is_default,
        "plan_name": "PROFESSIONAL",
        "time_zone": "America/New_York",
        "is_org_active": True,
        "currency_code": currency_code,
        "currency_symbol": "$" if currency_code == "USD" else currency_code,
        "price_precision": 2,
    }


def mock_all_module_endpoints(
    aioclient_mock: AiohttpClientMocker,
    *,
    api_root: str = API_ROOT_US,
    org_id: str = ORG_ID,
) -> None:
    """Register standard Zoho Books v3 list responses on aioclient_mock."""
    aioclient_mock.get(
        f"{api_root}/organizations",
        json={
            "code": 0,
            "message": "success",
            "organizations": [sample_organization_payload(org_id=org_id)],
        },
    )

    aioclient_mock.get(
        f"{api_root}/invoices",
        params={"status": "unpaid", "page": "1", "per_page": "200", "organization_id": org_id},
        json={
            "code": 0,
            "message": "success",
            "invoices": [
                {
                    "invoice_id": "9001",
                    "invoice_number": "INV-001",
                    "status": "overdue",
                    "due_date": "2026-10-01",
                    "currency_code": "USD",
                    "exchange_rate": 1,
                    "total": 1200,
                    "balance": 1000.50,
                },
                {
                    "invoice_id": "9002",
                    "invoice_number": "INV-002",
                    "status": "sent",
                    "due_date": "2099-12-31",
                    "currency_code": "EUR",
                    "exchange_rate": 1.10,
                    "total": 500,
                    "balance": 200,
                },
            ],
            "page_context": [{"page": 1, "per_page": 200, "has_more_page": False}],
        },
    )
    aioclient_mock.get(
        f"{api_root}/invoices",
        params={"status": "draft", "page": "1", "per_page": "200", "organization_id": org_id},
        json={
            "code": 0,
            "message": "success",
            "invoices": [{"invoice_id": "9003", "status": "draft", "balance": 300}],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )

    aioclient_mock.get(
        f"{api_root}/bills",
        params={
            "filter_by": "Status.Open",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "bills": [
                {
                    "bill_id": "7001",
                    "status": "open",
                    "due_date": "2099-12-31",
                    "currency_code": "USD",
                    "exchange_rate": 1,
                    "balance": 450.25,
                },
                {
                    "bill_id": "7002",
                    "status": "overdue",
                    "due_date": "2026-09-15",
                    "currency_code": "USD",
                    "exchange_rate": 1,
                    "balance": 150.00,
                },
            ],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )
    aioclient_mock.get(
        f"{api_root}/bills",
        params={
            "filter_by": "Status.Overdue",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "bills": [
                {
                    "bill_id": "7002",
                    "status": "overdue",
                    "due_date": "2026-09-15",
                    "currency_code": "USD",
                    "exchange_rate": 1,
                    "balance": 150.00,
                }
            ],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )
    aioclient_mock.get(
        f"{api_root}/bills",
        params={
            "filter_by": "Status.PartiallyPaid",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "bills": [],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )

    aioclient_mock.get(
        f"{api_root}/bankaccounts",
        params={
            "filter_by": "Status.Active",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "bankaccounts": [
                {
                    "account_id": "5001",
                    "account_name": "Operating Checking",
                    "account_type": "bank",
                    "currency_code": "USD",
                    "price_precision": 2,
                    "account_number": "80000009823",
                    "routing_number": "021000021",
                    "uncategorized_transactions": 3,
                    "is_active": True,
                    "balance": 15420.75,
                    "bank_balance": 15600.00,
                    "bcy_balance": 15420.75,
                    "bank_name": "Mercury",
                    "is_primary_account": True,
                },
                {
                    "account_id": "5002",
                    "account_name": "Corporate Card",
                    "account_type": "credit_card",
                    "currency_code": "EUR",
                    "price_precision": 2,
                    "account_number": "4111",
                    "uncategorized_transactions": 1,
                    "is_active": True,
                    "balance": 820.00,
                    "bank_balance": 820.00,
                    "bcy_balance": 902.00,
                    "bank_name": "Wise",
                    "is_primary_account": False,
                },
            ],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )

    aioclient_mock.get(
        f"{api_root}/expenses",
        json={
            "code": 0,
            "message": "success",
            "expenses": [
                {
                    "expense_id": "3001",
                    "currency_code": "USD",
                    "total": 240.50,
                    "bcy_total": 240.50,
                    "status": "unbilled",
                }
            ],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )

    aioclient_mock.get(
        f"{api_root}/contacts",
        params={
            "contact_type": "customer",
            "filter_by": "Status.Active",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "contacts": [
                {"contact_id": "101", "contact_name": "Acme Corp"},
                {"contact_id": "102", "contact_name": "Globex"},
            ],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )
    aioclient_mock.get(
        f"{api_root}/contacts",
        params={
            "contact_type": "vendor",
            "filter_by": "Status.Active",
            "page": "1",
            "per_page": "200",
            "organization_id": org_id,
        },
        json={
            "code": 0,
            "message": "success",
            "contacts": [{"contact_id": "201", "contact_name": "Cloud Hosting Ltd"}],
            "page_context": {"page": 1, "per_page": 200, "has_more_page": False},
        },
    )


@pytest.fixture
def self_client_entry() -> MockConfigEntry:
    """Create a MockConfigEntry configured with Zoho Self-Client credentials."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=ORG_ID,
        title="Zillium Inc",
        data={
            CONF_AUTH_MODE: AUTH_MODE_SELF_CLIENT,
            CONF_REGION: "us",
            CONF_CLIENT_ID: "1000.SELFCLIENTID",
            CONF_CLIENT_SECRET: "self_secret_xyz",
            CONF_ORGANIZATION_ID: ORG_ID,
            CONF_ORGANIZATION_NAME: "Zillium Inc",
            CONF_CURRENCY_CODE: "USD",
            CONF_TOKEN: {
                "access_token": "valid_access_token_123",
                "refresh_token": "permanent_refresh_token_456",
                "token_type": "Bearer",
                "expires_in": 3600,
                "expires_at": time.time() + 3600,
                "api_domain": "https://www.zohoapis.com",
                "accounts_url": "https://accounts.zoho.com",
                "region": "us",
            },
        },
    )


@pytest.fixture
def oauth2_entry() -> MockConfigEntry:
    """Create a MockConfigEntry configured with HA Application Credentials OAuth2."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=ORG_ID,
        title="Zillium Inc",
        data={
            "auth_implementation": DOMAIN,
            CONF_AUTH_MODE: AUTH_MODE_OAUTH2,
            CONF_REGION: "eu",
            CONF_ORGANIZATION_ID: ORG_ID,
            CONF_ORGANIZATION_NAME: "Zillium Inc",
            CONF_CURRENCY_CODE: "USD",
            CONF_TOKEN: {
                "access_token": "oauth_eu_access_token",
                "refresh_token": "oauth_eu_refresh_token",
                "token_type": "Bearer",
                "expires_in": 3600,
                "expires_at": time.time() + 3600,
                "api_domain": "https://www.zohoapis.eu",
                "accounts_url": "https://accounts.zoho.eu",
                "region": "eu",
            },
        },
    )
