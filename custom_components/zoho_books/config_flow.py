"""Config and options flows for Zoho Books."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any, override

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_CLIENT_ID, CONF_CLIENT_SECRET, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import probatio

from .api import ZohoBooksClient
from .auth import (
    StaticTokenZohoAuth,
    ZohoOAuth2Implementation,
    async_bootstrap_self_client_token,
    get_region_config,
)
from .const import (
    ALL_MODULES,
    AUTH_MODE_OAUTH2,
    AUTH_MODE_SELF_CLIENT,
    CONF_AUTH_MODE,
    CONF_CREDENTIAL_VALUE,
    CONF_CURRENCY_CODE,
    CONF_ENABLED_MODULES,
    CONF_GRANT_TYPE_CHOICE,
    CONF_ORGANIZATION_ID,
    CONF_ORGANIZATION_NAME,
    CONF_REGION,
    CONF_SCAN_INTERVAL_MINUTES,
    CREDENTIAL_KIND_GRANT_CODE,
    CREDENTIAL_KIND_REFRESH_TOKEN,
    DEFAULT_ENABLED_MODULES,
    DEFAULT_REGION,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    OAUTH_SCOPE_STRING,
    ZOHO_CONSOLE_URL,
    ZOHO_REGIONS,
)
from .exceptions import (
    ZohoBooksAuthError,
    ZohoBooksConnectionError,
    ZohoBooksError,
    ZohoBooksRateLimitError,
    ZohoBooksScopeError,
)
from .models import OrganizationSummary

_LOGGER = logging.getLogger(__name__)


def _region_selector() -> SelectSelector:
    """Build region selector covering all Zoho data centers."""
    options = [SelectOptionDict(value=cfg.code, label=cfg.label) for cfg in ZOHO_REGIONS.values()]
    return SelectSelector(
        SelectSelectorConfig(
            options=options,
            mode=SelectSelectorMode.DROPDOWN,
        )
    )


class ZohoBooksFlowHandler(
    config_entry_oauth2_flow.AbstractOAuth2FlowHandler,
    domain=DOMAIN,
):
    """Handle Zoho Books configuration and reauthentication flows."""

    DOMAIN = DOMAIN
    VERSION = 1

    def __init__(self) -> None:
        """Initialize flow state."""
        super().__init__()
        self._selected_region: str = DEFAULT_REGION
        self._pending_entry_data: dict[str, Any] = {}
        self._discovered_orgs: dict[str, OrganizationSummary] = {}

    @property
    @override
    def logger(self) -> logging.Logger:
        """Return flow logger."""
        return _LOGGER

    @property
    @override
    def extra_authorize_data(self) -> dict[str, Any]:
        """Include Zoho offline access and consent parameters."""
        return {
            "scope": OAUTH_SCOPE_STRING,
            "access_type": "offline",
            "prompt": "consent",
        }

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry[Any],
    ) -> ZohoBooksOptionsFlow:
        """Create the options flow handler."""
        del config_entry
        return ZohoBooksOptionsFlow()

    @override
    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Present menu choosing between Self-Client and Home Assistant OAuth 2.0."""
        del user_input
        return self.async_show_menu(
            step_id="user",
            menu_options=["self_client", "oauth2_region"],
        )

    async def async_step_oauth2_region(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Select Zoho data center prior to browser OAuth 2.0 redirect."""
        if user_input is not None:
            self._selected_region = str(user_input[CONF_REGION])
            return await self.async_step_pick_implementation()

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_REGION,
                    default=self._selected_region,
                ): _region_selector(),
            }
        )
        return self.async_show_form(
            step_id="oauth2_region",
            data_schema=schema,
            description_placeholders={"console_url": ZOHO_CONSOLE_URL},
        )

    @override
    async def async_step_auth(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Bind implementation to the chosen Zoho region before external redirect."""
        if user_input is None and isinstance(self.flow_impl, ZohoOAuth2Implementation):
            self.flow_impl = self.flow_impl.with_region(self._selected_region)
        return await super().async_step_auth(user_input)

    @override
    async def async_oauth_create_entry(
        self,
        data: dict[str, Any],
    ) -> ConfigFlowResult:
        """Finalize OAuth 2.0 token resolution and discover Zoho organizations."""
        region_cfg = get_region_config(self._selected_region)
        token = dict(data.get(CONF_TOKEN, {}))
        token.setdefault("region", region_cfg.code)
        token.setdefault("accounts_url", region_cfg.accounts_url)
        token.setdefault("api_domain", region_cfg.api_domain)

        merged_data: dict[str, Any] = {
            **data,
            CONF_AUTH_MODE: AUTH_MODE_OAUTH2,
            CONF_REGION: region_cfg.code,
            CONF_TOKEN: token,
        }

        if self.source == SOURCE_REAUTH:
            return await self._async_complete_reauth(merged_data)

        self._pending_entry_data = merged_data
        return await self._async_discover_organizations()

    async def async_step_self_client(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Configure Zoho Self-Client using a grant code or refresh token."""
        errors: dict[str, str] = {}
        default_client_id = ""
        default_secret = ""
        default_region = self._selected_region
        default_kind = CREDENTIAL_KIND_GRANT_CODE

        if self.source == SOURCE_REAUTH:
            reauth_entry = self._get_reauth_entry()
            default_client_id = str(reauth_entry.data.get(CONF_CLIENT_ID, ""))
            default_secret = str(reauth_entry.data.get(CONF_CLIENT_SECRET, ""))
            default_region = str(reauth_entry.data.get(CONF_REGION, DEFAULT_REGION))

        if user_input is not None:
            default_region = str(user_input[CONF_REGION])
            default_client_id = str(user_input[CONF_CLIENT_ID]).strip()
            default_secret = str(user_input[CONF_CLIENT_SECRET]).strip()
            default_kind = str(user_input[CONF_GRANT_TYPE_CHOICE])
            credential_value = str(user_input[CONF_CREDENTIAL_VALUE]).strip()

            session = async_get_clientsession(self.hass)
            try:
                token = await async_bootstrap_self_client_token(
                    session,
                    client_id=default_client_id,
                    client_secret=default_secret,
                    credential_kind=default_kind,
                    credential_value=credential_value,
                    region=default_region,
                )
            except ZohoBooksAuthError:
                errors["base"] = "invalid_auth"
            except ZohoBooksRateLimitError:
                errors["base"] = "rate_limited"
            except ZohoBooksConnectionError:
                errors["base"] = "cannot_connect"
            else:
                entry_payload: dict[str, Any] = {
                    CONF_AUTH_MODE: AUTH_MODE_SELF_CLIENT,
                    CONF_REGION: default_region,
                    CONF_CLIENT_ID: default_client_id,
                    CONF_CLIENT_SECRET: default_secret,
                    CONF_TOKEN: token,
                }
                if self.source == SOURCE_REAUTH:
                    return await self._async_complete_reauth(entry_payload)

                self._pending_entry_data = entry_payload
                return await self._async_discover_organizations()

        schema = probatio.Schema(
            {
                probatio.Required(CONF_REGION, default=default_region): _region_selector(),
                probatio.Required(CONF_CLIENT_ID, default=default_client_id): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.TEXT)
                ),
                probatio.Required(CONF_CLIENT_SECRET, default=default_secret): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
                probatio.Required(
                    CONF_GRANT_TYPE_CHOICE,
                    default=default_kind,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            CREDENTIAL_KIND_GRANT_CODE,
                            CREDENTIAL_KIND_REFRESH_TOKEN,
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                        translation_key="credential_kind",
                    )
                ),
                probatio.Required(CONF_CREDENTIAL_VALUE): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                ),
            }
        )

        return self.async_show_form(
            step_id="self_client",
            data_schema=schema,
            errors=errors,
            description_placeholders={
                "console_url": ZOHO_CONSOLE_URL,
                "scopes": OAUTH_SCOPE_STRING,
            },
        )

    async def _async_discover_organizations(self) -> ConfigFlowResult:
        """Fetch organizations and auto-select or prompt when multiple exist."""
        token = self._pending_entry_data[CONF_TOKEN]
        session = async_get_clientsession(self.hass)
        auth = StaticTokenZohoAuth(
            access_token=str(token["access_token"]),
            api_domain=str(token["api_domain"]),
        )
        client = ZohoBooksClient(session, auth)

        try:
            raw_orgs = await client.async_get_organizations()
        except ZohoBooksAuthError:
            return self.async_abort(reason="invalid_auth")
        except ZohoBooksScopeError:
            return self.async_abort(reason="missing_settings_scope")
        except ZohoBooksRateLimitError:
            return self.async_abort(reason="rate_limited")
        except ZohoBooksConnectionError, ZohoBooksError:
            return self.async_abort(reason="cannot_connect")

        summaries = [
            OrganizationSummary.from_api(item) for item in raw_orgs if item.get("organization_id")
        ]
        if not summaries:
            return self.async_abort(reason="no_organizations")

        if len(summaries) == 1:
            return await self._async_finish_with_organization(summaries[0])

        self._discovered_orgs = {org.organization_id: org for org in summaries}
        return await self.async_step_organization()

    async def async_step_organization(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Let the user choose which Zoho Books organization to track."""
        if user_input is not None:
            chosen_id = str(user_input[CONF_ORGANIZATION_ID])
            chosen_org = self._discovered_orgs[chosen_id]
            return await self._async_finish_with_organization(chosen_org)

        default_org_id = next(
            (org.organization_id for org in self._discovered_orgs.values() if org.is_default_org),
            next(iter(self._discovered_orgs)),
        )
        options = [
            SelectOptionDict(
                value=org.organization_id,
                label=f"{org.name} ({org.currency_code}) [{org.organization_id}]",
            )
            for org in self._discovered_orgs.values()
        ]
        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_ORGANIZATION_ID,
                    default=default_org_id,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=options,
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="organization",
            data_schema=schema,
        )

    async def _async_finish_with_organization(
        self,
        organization: OrganizationSummary,
    ) -> ConfigFlowResult:
        """Set unique_id to organization_id and create the config entry."""
        await self.async_set_unique_id(organization.organization_id)
        self._abort_if_unique_id_configured()

        entry_data = {
            **self._pending_entry_data,
            CONF_ORGANIZATION_ID: organization.organization_id,
            CONF_ORGANIZATION_NAME: organization.name,
            CONF_CURRENCY_CODE: organization.currency_code,
        }
        return self.async_create_entry(
            title=organization.name,
            data=entry_data,
        )

    async def async_step_reauth(
        self,
        entry_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Initiate reauthentication when stored Zoho credentials fail."""
        self._selected_region = str(entry_data.get(CONF_REGION, DEFAULT_REGION))
        if entry_data.get(CONF_AUTH_MODE) == AUTH_MODE_SELF_CLIENT:
            return await self.async_step_self_client()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Confirm OAuth 2.0 reauthentication and launch browser login."""
        reauth_entry = self._get_reauth_entry()
        if user_input is not None:
            return await self.async_step_pick_implementation()

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema({}),
            description_placeholders={"name": reauth_entry.title},
        )

    async def _async_complete_reauth(
        self,
        updated_auth_data: Mapping[str, Any],
    ) -> ConfigFlowResult:
        """Verify refreshed token can access the configured organization and reload."""
        reauth_entry = self._get_reauth_entry()
        expected_org_id = str(reauth_entry.data[CONF_ORGANIZATION_ID])
        token = updated_auth_data[CONF_TOKEN]

        session = async_get_clientsession(self.hass)
        auth = StaticTokenZohoAuth(
            access_token=str(token["access_token"]),
            api_domain=str(token["api_domain"]),
        )
        client = ZohoBooksClient(session, auth, organization_id=expected_org_id)

        try:
            orgs = await client.async_get_organizations()
        except ZohoBooksScopeError:
            orgs = []
        except ZohoBooksAuthError:
            return self.async_abort(reason="invalid_auth")
        except ZohoBooksRateLimitError:
            return self.async_abort(reason="rate_limited")
        except ZohoBooksConnectionError, ZohoBooksError:
            return self.async_abort(reason="cannot_connect")

        if orgs and not any(str(item.get("organization_id")) == expected_org_id for item in orgs):
            return self.async_abort(reason="wrong_account")

        return self.async_update_reload_and_abort(
            reauth_entry,
            data_updates=dict(updated_auth_data),
        )


class ZohoBooksOptionsFlow(OptionsFlowWithReload):
    """Options flow controlling polling interval and active Zoho Books modules."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Manage Zoho Books polling and module options."""
        errors: dict[str, str] = {}

        if user_input is not None:
            modules = user_input.get(CONF_ENABLED_MODULES, [])
            if not modules:
                errors[CONF_ENABLED_MODULES] = "no_modules_selected"
            else:
                return self.async_create_entry(
                    data={
                        CONF_SCAN_INTERVAL_MINUTES: int(user_input[CONF_SCAN_INTERVAL_MINUTES]),
                        CONF_ENABLED_MODULES: list(modules),
                    }
                )

        current_interval = int(
            self.config_entry.options.get(
                CONF_SCAN_INTERVAL_MINUTES,
                DEFAULT_SCAN_INTERVAL_MINUTES,
            )
        )
        current_modules = list(
            self.config_entry.options.get(
                CONF_ENABLED_MODULES,
                list(DEFAULT_ENABLED_MODULES),
            )
        )

        schema = probatio.Schema(
            {
                probatio.Required(
                    CONF_SCAN_INTERVAL_MINUTES,
                    default=current_interval,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_MINUTES,
                        max=MAX_SCAN_INTERVAL_MINUTES,
                        step=5,
                        unit_of_measurement="min",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                probatio.Required(
                    CONF_ENABLED_MODULES,
                    default=current_modules,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=list(ALL_MODULES),
                        multiple=True,
                        mode=SelectSelectorMode.LIST,
                        translation_key="enabled_modules",
                    )
                ),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
        )
