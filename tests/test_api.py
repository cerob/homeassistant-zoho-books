"""Tests for the ZohoBooksClient HTTP, pagination, retry, and error handling."""

from __future__ import annotations

from typing import Any, override

from aiohttp import ClientConnectionError
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)
from yarl import URL

from custom_components.zoho_books.api import ZohoBooksClient
from custom_components.zoho_books.auth import AbstractZohoAuth
from custom_components.zoho_books.exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
    ZohoBooksError,
    ZohoBooksRateLimitError,
    ZohoBooksScopeError,
)

from .conftest import API_ROOT_US, ORG_ID


class _RotatingStubAuth(AbstractZohoAuth):
    """Test auth provider tracking force_refresh calls."""

    def __init__(self, tokens: list[str]) -> None:
        self._tokens = tokens
        self.calls: list[bool] = []

    @property
    @override
    def api_domain(self) -> str:
        return "https://www.zohoapis.com"

    @override
    async def async_get_access_token(self, *, force_refresh: bool = False) -> str:
        self.calls.append(force_refresh)
        return self._tokens.pop(0) if len(self._tokens) > 1 else self._tokens[0]


async def test_client_sends_zoho_oauthtoken_header_and_paginates(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify Zoho-oauthtoken header format and multi-page collection across shapes."""
    session = async_get_clientsession(hass)
    auth = _RotatingStubAuth(["token_abc"])
    client = ZohoBooksClient(session, auth).with_organization(ORG_ID)
    assert client.organization_id == ORG_ID

    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        params={"status": "unpaid", "page": "1", "per_page": "2", "organization_id": ORG_ID},
        json={
            "code": 0,
            "invoices": [{"invoice_id": "1"}, {"invoice_id": "2"}],
            "page_context": [{"page": 1, "per_page": 2, "has_more_page": True}],
        },
    )
    aioclient_mock.get(
        f"{API_ROOT_US}/invoices",
        params={"status": "unpaid", "page": "2", "per_page": "2", "organization_id": ORG_ID},
        json={
            "code": 0,
            "invoices": [{"invoice_id": "3"}],
            "page_context": {"page": 2, "per_page": 2, "has_more_page": False},
        },
    )

    rows = await client.async_list_all(
        "invoices",
        "invoices",
        params={"status": "unpaid"},
        per_page=2,
    )
    assert [row["invoice_id"] for row in rows] == ["1", "2", "3"]

    sent_headers = aioclient_mock.mock_calls[0][3]
    assert sent_headers["Authorization"] == "Zoho-oauthtoken token_abc"


async def test_client_pagination_respects_max_pages(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Stop paginating once max_pages is reached even if has_more_page stays True."""
    session = async_get_clientsession(hass)
    client = ZohoBooksClient(session, _RotatingStubAuth(["tok"]), organization_id=ORG_ID)

    aioclient_mock.get(
        f"{API_ROOT_US}/contacts",
        json={
            "code": 0,
            "contacts": [{"contact_id": "c1"}],
            "page_context": {"has_more_page": True},
        },
    )
    rows = await client.async_list_all("/contacts", "contacts", max_pages=2)
    assert len(rows) == 2


async def test_client_retries_once_on_401_then_succeeds_or_fails(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify 401 triggers force_refresh=True and succeeds on second attempt."""
    session = async_get_clientsession(hass)
    auth = _RotatingStubAuth(["stale_token", "fresh_token"])
    client = ZohoBooksClient(session, auth, organization_id=ORG_ID)

    attempts = 0

    async def _respond(method: str, url: URL, data: Any) -> AiohttpClientMockResponse:
        nonlocal attempts
        del data
        attempts += 1
        if attempts == 1:
            return AiohttpClientMockResponse(
                method,
                url,
                status=401,
                json={"code": 14, "message": "Invalid AuthToken"},
            )
        return AiohttpClientMockResponse(
            method,
            url,
            status=200,
            json={"code": 0, "organizations": [{"organization_id": ORG_ID, "name": "Org"}]},
        )

    aioclient_mock.get(f"{API_ROOT_US}/organizations", side_effect=_respond)

    orgs = await client.async_get_organizations()
    assert len(orgs) == 1
    assert auth.calls == [False, True]

    # Persistent 401 raises ZohoBooksAuthError after single retry
    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"{API_ROOT_US}/organizations",
        status=401,
        json={"code": 14, "message": "Revoked"},
    )
    with pytest.raises(ZohoBooksAuthError):
        await client.async_get_organizations()


@pytest.mark.parametrize(
    ("status", "payload", "expected_exc"),
    [
        (429, {"code": 45, "message": "Daily limit exceeded"}, ZohoBooksRateLimitError),
        (200, {"code": 1070, "message": "Too many concurrent calls"}, ZohoBooksRateLimitError),
        (403, {"code": 57, "message": "Not authorized"}, ZohoBooksScopeError),
        (400, {"code": 99, "message": "Missing oauthscope for resource"}, ZohoBooksScopeError),
        (200, {"code": 99, "message": "Not authorized to perform action"}, ZohoBooksScopeError),
        (200, {"code": 1004, "message": "Business error"}, ZohoBooksError),
        (400, {"code": 14, "message": "Invalid AuthToken"}, ZohoBooksAuthError),
        (500, {"code": 5, "message": "Internal error"}, ZohoBooksConnectionError),
        (400, {"code": 1004, "message": "Invalid filter parameter"}, ZohoBooksError),
    ],
)
async def test_client_maps_zoho_error_codes_and_http_statuses(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int,
    payload: dict[str, object],
    expected_exc: type[Exception],
) -> None:
    """Verify Zoho error codes and HTTP status codes raise specific exceptions."""
    session = async_get_clientsession(hass)
    auth = _RotatingStubAuth(["tok"])
    client = ZohoBooksClient(session, auth, organization_id=ORG_ID)

    aioclient_mock.get(f"{API_ROOT_US}/bills", status=status, json=payload)

    with pytest.raises(expected_exc):
        await client.async_get("/bills")


async def test_client_handles_non_json_and_network_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """Verify HTML error pages, non-dict JSON roots, and network errors map cleanly."""
    session = async_get_clientsession(hass)
    client = ZohoBooksClient(session, _RotatingStubAuth(["tok"]), organization_id=ORG_ID)

    aioclient_mock.get(f"{API_ROOT_US}/bills", status=502, text="<html>Bad Gateway</html>")
    with pytest.raises(ZohoBooksConnectionError):
        await client.async_get("/bills")

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API_ROOT_US}/bills", status=200, text="not-json")
    with pytest.raises(ZohoBooksConnectionError):
        await client.async_get("/bills")

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API_ROOT_US}/bills", status=200, json=["unexpected_array"])
    with pytest.raises(ZohoBooksConnectionError):
        await client.async_get("/bills")

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API_ROOT_US}/bills", exc=ClientConnectionError("reset"))
    with pytest.raises(ZohoBooksConnectionError):
        await client.async_get("/bills")


async def test_client_requires_organization_id_for_scoped_endpoints(
    hass: HomeAssistant,
) -> None:
    """Calling async_get without organization_id raises ZohoBooksError."""
    session = async_get_clientsession(hass)
    client = ZohoBooksClient(session, _RotatingStubAuth(["tok"]))

    with pytest.raises(ZohoBooksError):
        await client.async_get("/invoices")
