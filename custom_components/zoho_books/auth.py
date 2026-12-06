"""Authentication helpers for Zoho Books (OAuth 2.0 redirect and Self-Client)."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from http import HTTPStatus
import logging
import time
from typing import Any, cast, override

from aiohttp import ClientError, ClientResponseError, ClientSession, ClientTimeout, RequestInfo
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestError,
    OAuth2TokenRequestReauthError,
    OAuth2TokenRequestTransientError,
)
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from .const import (
    CREDENTIAL_KIND_GRANT_CODE,
    DEFAULT_REGION,
    DOMAIN,
    OAUTH_SCOPE_STRING,
    REQUEST_TIMEOUT_SECONDS,
    TOKEN_EXPIRY_BUFFER_SECONDS,
    ZOHO_REGIONS,
    ZohoRegionConfig,
)
from .exceptions import ZohoBooksAuthError, ZohoBooksConnectionError, ZohoBooksRateLimitError

_LOGGER = logging.getLogger(__name__)

_PERMANENT_OAUTH_ERRORS: frozenset[str] = frozenset(
    {
        "access_denied",
        "invalid_client",
        "invalid_client_secret",
        "invalid_code",
        "invalid_grant",
        "invalid_redirect_uri",
        "unauthorized_client",
    }
)


def get_region_config(region: str | None) -> ZohoRegionConfig:
    """Return ZohoRegionConfig for code, falling back to US."""
    if region and region in ZOHO_REGIONS:
        return ZOHO_REGIONS[region]
    return ZOHO_REGIONS[DEFAULT_REGION]


class ZohoOAuth2Implementation(config_entry_oauth2_flow.LocalOAuth2Implementation):
    """Zoho OAuth 2.0 implementation supporting regional Zoho Accounts servers."""

    def __init__(
        self,
        hass: HomeAssistant,
        auth_domain: str,
        client_id: str,
        client_secret: str,
        *,
        name: str | None = None,
        region: str = DEFAULT_REGION,
    ) -> None:
        """Initialize the Zoho OAuth 2.0 implementation."""
        region_cfg = get_region_config(region)
        super().__init__(
            hass,
            auth_domain,
            client_id.strip(),
            client_secret.strip(),
            region_cfg.authorize_url,
            region_cfg.token_url,
        )
        self._name = name
        self.region = region_cfg.code

    @property
    @override
    def name(self) -> str:
        """Return display name of the credential."""
        return self._name or f"Zoho ({self.client_id[:10]}...)"

    @property
    @override
    def service_domain(self) -> str:
        """Return integration domain served by this implementation."""
        return DOMAIN

    @property
    @override
    def extra_authorize_data(self) -> dict[str, Any]:
        """Request offline refresh tokens and explicit consent."""
        return {
            "scope": OAUTH_SCOPE_STRING,
            "access_type": "offline",
            "prompt": "consent",
        }

    def with_region(self, region: str) -> ZohoOAuth2Implementation:
        """Return a copy bound to the selected Zoho data center."""
        return ZohoOAuth2Implementation(
            self.hass,
            self._domain,
            self.client_id,
            self.client_secret,
            name=self._name,
            region=region,
        )

    @override
    async def async_resolve_external_data(self, external_data: Any) -> dict[str, Any]:
        """Exchange authorization code for access and refresh tokens."""
        region_cfg = get_region_config(self.region)
        token = await self._zoho_token_request(
            {
                "grant_type": "authorization_code",
                "code": external_data["code"],
                "redirect_uri": external_data["state"]["redirect_uri"],
            },
            token_url=region_cfg.token_url,
        )
        if not token.get("refresh_token"):
            _LOGGER.error("Zoho token response omitted refresh_token")
            raise OAuth2TokenRequestConnectionError(domain=self.service_domain)

        token["region"] = region_cfg.code
        token["accounts_url"] = region_cfg.accounts_url
        token.setdefault("api_domain", region_cfg.api_domain)
        return token

    @override
    async def _async_refresh_token(self, token: dict[str, Any]) -> dict[str, Any]:
        """Refresh an access token against the issuing regional Zoho server."""
        region_cfg = get_region_config(cast(str | None, token.get("region")) or self.region)
        accounts_url = cast(str | None, token.get("accounts_url")) or region_cfg.accounts_url
        token_url = f"{accounts_url.rstrip('/')}/oauth/v2/token"

        new_token = await self._zoho_token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": token["refresh_token"],
            },
            token_url=token_url,
        )
        if not new_token.get("access_token"):
            raise OAuth2TokenRequestConnectionError(domain=self.service_domain)

        merged = {**token, **new_token}
        merged.setdefault("region", region_cfg.code)
        merged.setdefault("accounts_url", accounts_url)
        merged.setdefault("api_domain", region_cfg.api_domain)
        return merged

    async def _zoho_token_request(self, data: dict[str, Any], *, token_url: str) -> dict[str, Any]:
        """Execute a POST against Zoho /oauth/v2/token and handle HTTP-200 error bodies."""
        session = async_get_clientsession(self.hass)
        payload_form = {
            **data,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }

        try:
            async with session.post(
                token_url,
                data=payload_form,
                timeout=ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
            ) as resp:
                req_info = _extract_request_info(resp, token_url)
                history = tuple(getattr(resp, "history", ()))
                if resp.status == HTTPStatus.TOO_MANY_REQUESTS or 500 <= resp.status <= 599:
                    raise OAuth2TokenRequestTransientError(
                        domain=self.service_domain,
                        request_info=req_info,
                        history=history,
                        status=resp.status,
                        message=f"Zoho token endpoint returned HTTP {resp.status}",
                        headers=resp.headers,
                    )
                if 400 <= resp.status <= 499:
                    raise OAuth2TokenRequestReauthError(
                        domain=self.service_domain,
                        request_info=req_info,
                        history=history,
                        status=resp.status,
                        message=f"Zoho token endpoint rejected request ({resp.status})",
                        headers=resp.headers,
                    )

                try:
                    body = cast(dict[str, Any], await resp.json(content_type=None))
                except ValueError as err:
                    raise OAuth2TokenRequestConnectionError(domain=self.service_domain) from err

                if error_code := body.get("error"):
                    error_str = str(error_code)
                    _LOGGER.warning("Zoho OAuth token error: %s", error_str)
                    if error_str in _PERMANENT_OAUTH_ERRORS:
                        raise OAuth2TokenRequestReauthError(
                            domain=self.service_domain,
                            request_info=req_info,
                            history=history,
                            status=HTTPStatus.UNAUTHORIZED,
                            message=error_str,
                            headers=resp.headers,
                        )
                    raise OAuth2TokenRequestError(
                        domain=self.service_domain,
                        request_info=req_info,
                        history=history,
                        status=HTTPStatus.BAD_REQUEST,
                        message=error_str,
                        headers=resp.headers,
                    )

                return body
        except OAuth2TokenRequestError, OAuth2TokenRequestConnectionError:
            raise
        except ClientResponseError as err:
            raise OAuth2TokenRequestConnectionError(domain=self.service_domain) from err
        except (ClientError, TimeoutError) as err:
            raise OAuth2TokenRequestConnectionError(domain=self.service_domain) from err


async def async_bootstrap_self_client_token(
    session: ClientSession,
    *,
    client_id: str,
    client_secret: str,
    credential_kind: str,
    credential_value: str,
    region: str,
) -> dict[str, Any]:
    """Exchange a Self-Client grant code or validate an existing refresh token."""
    region_cfg = get_region_config(region)
    clean_id = client_id.strip()
    clean_secret = client_secret.strip()
    clean_value = credential_value.strip()

    form_data: dict[str, str] = {
        "client_id": clean_id,
        "client_secret": clean_secret,
    }
    if credential_kind == CREDENTIAL_KIND_GRANT_CODE:
        form_data["grant_type"] = "authorization_code"
        form_data["code"] = clean_value
    else:
        form_data["grant_type"] = "refresh_token"
        form_data["refresh_token"] = clean_value

    try:
        async with session.post(
            region_cfg.token_url,
            data=form_data,
            timeout=ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
        ) as resp:
            if resp.status == HTTPStatus.TOO_MANY_REQUESTS:
                raise ZohoBooksRateLimitError("Zoho Accounts rate limit reached")
            if resp.status >= 500:
                raise ZohoBooksConnectionError(f"Zoho Accounts unavailable (HTTP {resp.status})")
            if 400 <= resp.status < 500:
                raise ZohoBooksAuthError(f"Zoho Accounts rejected credentials ({resp.status})")

            try:
                payload = cast(dict[str, Any], await resp.json(content_type=None))
            except ValueError as err:
                raise ZohoBooksConnectionError(
                    "Invalid JSON from Zoho Accounts token endpoint"
                ) from err
    except ZohoBooksAuthError, ZohoBooksConnectionError, ZohoBooksRateLimitError:
        raise
    except (ClientError, TimeoutError) as err:
        raise ZohoBooksConnectionError(
            f"Unable to reach Zoho Accounts ({region_cfg.accounts_url}): {err}"
        ) from err

    if error_code := payload.get("error"):
        raise ZohoBooksAuthError(f"Zoho OAuth error: {error_code}", code=str(error_code))

    access_token = payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise ZohoBooksConnectionError("Zoho Accounts did not return an access_token")

    refresh_token = payload.get("refresh_token")
    if credential_kind != CREDENTIAL_KIND_GRANT_CODE and not refresh_token:
        refresh_token = clean_value
    if not isinstance(refresh_token, str) or not refresh_token:
        raise ZohoBooksAuthError("Zoho Accounts did not return a refresh_token")

    try:
        expires_in = int(payload.get("expires_in", 3600))
    except TypeError, ValueError:
        expires_in = 3600

    api_domain = payload.get("api_domain")
    if not isinstance(api_domain, str) or not api_domain:
        api_domain = region_cfg.api_domain

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": payload.get("token_type", "Bearer"),
        "expires_in": expires_in,
        "expires_at": time.time() + expires_in,
        "api_domain": api_domain.rstrip("/"),
        "accounts_url": region_cfg.accounts_url,
        "region": region_cfg.code,
    }


class AbstractZohoAuth(ABC):
    """Runtime token provider consumed by ZohoBooksClient."""

    @property
    @abstractmethod
    def api_domain(self) -> str:
        """Return base Zoho API domain (for example https://www.zohoapis.com)."""

    @abstractmethod
    async def async_get_access_token(self, *, force_refresh: bool = False) -> str:
        """Return a valid Zoho access token, refreshing if needed."""


class StaticTokenZohoAuth(AbstractZohoAuth):
    """Lightweight auth wrapper used during Config Flow organization discovery."""

    def __init__(self, access_token: str, api_domain: str) -> None:
        """Initialize with an already-minted access token."""
        self._access_token = access_token
        self._api_domain = api_domain.rstrip("/")

    @property
    @override
    def api_domain(self) -> str:
        """Return API domain."""
        return self._api_domain

    @override
    async def async_get_access_token(self, *, force_refresh: bool = False) -> str:
        """Return static token or fail on forced refresh."""
        if force_refresh:
            raise ZohoBooksAuthError("Access token rejected during initial setup")
        return self._access_token


class OAuth2SessionZohoAuth(AbstractZohoAuth):
    """Runtime auth backed by Home Assistant's OAuth2Session."""

    def __init__(
        self,
        oauth_session: config_entry_oauth2_flow.OAuth2Session,
        *,
        fallback_region: str = DEFAULT_REGION,
    ) -> None:
        """Initialize OAuth2Session wrapper."""
        self._oauth_session = oauth_session
        self._fallback_region = fallback_region

    @property
    @override
    def api_domain(self) -> str:
        """Return regional Zoho API domain from token metadata."""
        token = self._oauth_session.token
        domain = token.get("api_domain")
        if isinstance(domain, str) and domain:
            return domain.rstrip("/")
        region = cast(str | None, token.get("region")) or self._fallback_region
        return get_region_config(region).api_domain

    @override
    async def async_get_access_token(self, *, force_refresh: bool = False) -> str:
        """Ensure token validity via OAuth2Session and return access_token."""
        if force_refresh:
            entry = self._oauth_session.config_entry
            expired_token = {**self._oauth_session.token, "expires_at": 0.0}
            self._oauth_session.hass.config_entries.async_update_entry(
                entry,
                data={**entry.data, CONF_TOKEN: expired_token},
            )

        try:
            await self._oauth_session.async_ensure_token_valid()
        except OAuth2TokenRequestReauthError as err:
            raise ZohoBooksAuthError(f"OAuth2 reauthentication required: {err}") from err
        except (OAuth2TokenRequestError, OAuth2TokenRequestConnectionError, ClientError) as err:
            raise ZohoBooksConnectionError(f"OAuth2 token refresh failed: {err}") from err

        access_token = self._oauth_session.token.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise ZohoBooksConnectionError("OAuth2 session returned an empty access_token")
        return access_token


class SelfClientZohoAuth(AbstractZohoAuth):
    """Runtime auth backed by Zoho Self-Client credentials stored on ConfigEntry."""

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry[Any],
        session: ClientSession,
    ) -> None:
        """Initialize Self-Client auth manager."""
        self._hass = hass
        self._entry = config_entry
        self._session = session
        self._lock = asyncio.Lock()

    @property
    def _token(self) -> dict[str, Any]:
        """Return token dictionary from config entry data."""
        return cast(dict[str, Any], self._entry.data.get(CONF_TOKEN, {}))

    @property
    @override
    def api_domain(self) -> str:
        """Return API domain stored in token or region configuration."""
        domain = self._token.get("api_domain")
        if isinstance(domain, str) and domain:
            return domain.rstrip("/")
        region = cast(str | None, self._entry.data.get("region"))
        return get_region_config(region).api_domain

    def _is_token_valid(self) -> bool:
        """Return True when cached access_token has sufficient remaining lifetime."""
        token = self._token
        access_token = token.get("access_token")
        expires_at = token.get("expires_at")
        if not isinstance(access_token, str) or not access_token:
            return False
        if not isinstance(expires_at, (int, float)):
            return False
        return float(expires_at) > time.time() + TOKEN_EXPIRY_BUFFER_SECONDS

    @override
    async def async_get_access_token(self, *, force_refresh: bool = False) -> str:
        """Return cached access token or refresh using Self-Client credentials."""
        async with self._lock:
            if not force_refresh and self._is_token_valid():
                return cast(str, self._token["access_token"])

            region = cast(
                str,
                self._token.get("region") or self._entry.data.get("region") or DEFAULT_REGION,
            )
            refresh_token = cast(str | None, self._token.get("refresh_token"))
            client_id = cast(str | None, self._entry.data.get(CONF_CLIENT_ID))
            client_secret = cast(str | None, self._entry.data.get(CONF_CLIENT_SECRET))

            if not refresh_token or not client_id or not client_secret:
                raise ZohoBooksAuthError("Missing Self-Client credentials in config entry")

            refreshed = await async_bootstrap_self_client_token(
                self._session,
                client_id=client_id,
                client_secret=client_secret,
                credential_kind="refresh_token",
                credential_value=refresh_token,
                region=region,
            )
            self._hass.config_entries.async_update_entry(
                self._entry,
                data={**self._entry.data, CONF_TOKEN: refreshed},
            )
            return cast(str, refreshed["access_token"])


def _extract_request_info(resp: Any, token_url: str) -> RequestInfo:
    """Return aiohttp RequestInfo from response or synthesize one for test doubles."""
    info = getattr(resp, "request_info", None)
    if isinstance(info, RequestInfo):
        return info
    parsed_url = URL(token_url)
    return RequestInfo(
        url=parsed_url,
        method="POST",
        headers=CIMultiDictProxy(CIMultiDict()),
        real_url=parsed_url,
    )
