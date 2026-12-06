"""Async client for Zoho Books API v3."""

from __future__ import annotations

from collections.abc import Mapping
from http import HTTPStatus
import logging
from typing import Any, cast

from aiohttp import ClientError, ClientSession, ClientTimeout

from .auth import AbstractZohoAuth
from .const import (
    API_BASE_PATH,
    DEFAULT_PAGE_SIZE,
    MAX_PAGINATION_PAGES,
    REQUEST_TIMEOUT_SECONDS,
)
from .exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
    ZohoBooksError,
    ZohoBooksRateLimitError,
    ZohoBooksScopeError,
)

_LOGGER = logging.getLogger(__name__)

_RATE_LIMIT_CODES: frozenset[int] = frozenset({44, 45, 1070})
_AUTH_CODES: frozenset[int] = frozenset({14})
_SCOPE_CODES: frozenset[int] = frozenset({57})


class ZohoBooksClient:
    """Typed async HTTP client for Zoho Books API v3."""

    def __init__(
        self,
        session: ClientSession,
        auth: AbstractZohoAuth,
        *,
        organization_id: str | None = None,
    ) -> None:
        """Initialize the Zoho Books API client."""
        self._session = session
        self._auth = auth
        self._organization_id = organization_id

    @property
    def organization_id(self) -> str | None:
        """Return configured organization ID."""
        return self._organization_id

    def with_organization(self, organization_id: str) -> ZohoBooksClient:
        """Return a shallow client bound to a specific Zoho Books organization."""
        return ZohoBooksClient(
            self._session,
            self._auth,
            organization_id=organization_id,
        )

    async def async_get_organizations(self) -> list[dict[str, Any]]:
        """Return all Zoho Books organizations visible to the authenticated user."""
        payload = await self._async_request(
            "GET",
            "/organizations",
            require_organization=False,
        )
        organizations = payload.get("organizations")
        if not isinstance(organizations, list):
            return []
        return [org for org in organizations if isinstance(org, dict)]

    async def async_get(
        self,
        path: str,
        params: Mapping[str, str | int] | None = None,
    ) -> dict[str, Any]:
        """Perform an organization-scoped GET request against Zoho Books v3."""
        return await self._async_request("GET", path, params=params)

    async def async_list_all(
        self,
        path: str,
        collection_key: str,
        *,
        params: Mapping[str, str | int] | None = None,
        per_page: int = DEFAULT_PAGE_SIZE,
        max_pages: int = MAX_PAGINATION_PAGES,
    ) -> list[dict[str, Any]]:
        """Fetch paginated Zoho Books list records using page_context."""
        collected: list[dict[str, Any]] = []
        base_params: dict[str, str | int] = dict(params) if params else {}

        for page in range(1, max_pages + 1):
            page_params = {
                **base_params,
                "page": page,
                "per_page": per_page,
            }
            payload = await self.async_get(path, params=page_params)
            rows = payload.get(collection_key)
            if isinstance(rows, list):
                collected.extend(row for row in rows if isinstance(row, dict))

            if not _extract_has_more_page(payload.get("page_context")):
                break
        else:
            _LOGGER.debug(
                "Pagination cap (%s pages) reached for %s; returning %s rows",
                max_pages,
                path,
                len(collected),
            )

        return collected

    async def _async_request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str | int] | None = None,
        require_organization: bool = True,
    ) -> dict[str, Any]:
        """Send an authenticated HTTP request, retrying once on HTTP 401."""
        query: dict[str, str | int] = dict(params) if params else {}
        if require_organization:
            if not self._organization_id:
                raise ZohoBooksError("organization_id is required for this endpoint")
            query["organization_id"] = self._organization_id

        clean_path = path if path.startswith("/") else f"/{path}"

        for attempt in range(2):
            access_token = await self._auth.async_get_access_token(force_refresh=attempt > 0)
            url = f"{self._auth.api_domain}{API_BASE_PATH}{clean_path}"
            headers = {
                "Authorization": f"Zoho-oauthtoken {access_token}",
                "Accept": "application/json",
            }

            try:
                async with self._session.request(
                    method,
                    url,
                    params=query,
                    headers=headers,
                    timeout=ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
                ) as resp:
                    status = resp.status
                    body = await _safe_read_json(resp)

                    if status == HTTPStatus.UNAUTHORIZED:
                        if attempt == 0:
                            _LOGGER.debug(
                                "Zoho Books returned 401 on %s; refreshing token and retrying",
                                clean_path,
                            )
                            continue
                        message = _extract_message(body, "Unauthorized Zoho Books token")
                        raise ZohoBooksAuthError(message, code=status)

                    _raise_for_error_response(status, body, clean_path)
                    return body
            except (
                ZohoBooksAuthError,
                ZohoBooksScopeError,
                ZohoBooksRateLimitError,
                ZohoBooksConnectionError,
                ZohoBooksError,
            ):
                raise
            except (ClientError, TimeoutError) as err:
                raise ZohoBooksConnectionError(
                    f"Request to Zoho Books {clean_path} failed: {err}"
                ) from err

        raise ZohoBooksAuthError("Authentication retry exhausted")


async def _safe_read_json(resp: Any) -> dict[str, Any]:
    """Parse JSON body into a dict, raising ZohoBooksConnectionError on invalid body."""
    try:
        parsed = await resp.json(content_type=None)
    except ValueError as err:
        if resp.status >= 500:
            raise ZohoBooksConnectionError(f"Zoho Books server error (HTTP {resp.status})") from err
        raise ZohoBooksConnectionError(
            f"Unexpected non-JSON response from Zoho Books (HTTP {resp.status})"
        ) from err

    if not isinstance(parsed, dict):
        raise ZohoBooksConnectionError("Unexpected JSON payload root from Zoho Books")
    return cast(dict[str, Any], parsed)


def _extract_message(body: Mapping[str, Any], default: str) -> str:
    """Extract human-readable error message from a Zoho response dictionary."""
    msg = body.get("message")
    if isinstance(msg, str) and msg.strip():
        return msg.strip()
    return default


def _extract_has_more_page(page_context: Any) -> bool:
    """Normalize Zoho page_context (dict or single-element list) to boolean."""
    ctx: Mapping[str, Any] | None = None
    if isinstance(page_context, Mapping):
        ctx = page_context
    elif isinstance(page_context, list) and page_context and isinstance(page_context[0], Mapping):
        ctx = page_context[0]

    if ctx is None:
        return False
    return bool(ctx.get("has_more_page"))


def _raise_for_error_response(
    status: int,
    body: Mapping[str, Any],
    path: str,
) -> None:
    """Inspect HTTP status and Zoho JSON code, raising the appropriate exception."""
    raw_code = body.get("code")
    zoho_code = raw_code if isinstance(raw_code, int) else None
    message = _extract_message(body, f"Zoho Books error on {path} (HTTP {status})")

    if status == HTTPStatus.TOO_MANY_REQUESTS or zoho_code in _RATE_LIMIT_CODES:
        raise ZohoBooksRateLimitError(message, code=zoho_code or status)

    if status == HTTPStatus.FORBIDDEN or zoho_code in _SCOPE_CODES:
        raise ZohoBooksScopeError(message, code=zoho_code or status)

    if zoho_code in _AUTH_CODES:
        raise ZohoBooksAuthError(message, code=zoho_code)

    if status >= 500:
        raise ZohoBooksConnectionError(message, code=zoho_code or status)

    if status >= 400:
        lowered = message.lower()
        if "oauthscope" in lowered or "not authorized to perform" in lowered:
            raise ZohoBooksScopeError(message, code=zoho_code or status)
        raise ZohoBooksError(message, code=zoho_code or status)

    if zoho_code not in (None, 0):
        lowered = message.lower()
        if "oauthscope" in lowered or "not authorized to perform" in lowered:
            raise ZohoBooksScopeError(message, code=zoho_code)
        raise ZohoBooksError(message, code=zoho_code)
