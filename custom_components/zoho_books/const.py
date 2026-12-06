"""Constants for the Zoho Books integration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Final

from homeassistant.const import Platform

DOMAIN: Final = "zoho_books"
PLATFORMS: Final[list[Platform]] = [Platform.SENSOR]

MANUFACTURER: Final = "Zoho Corporation"
API_BASE_PATH: Final = "/books/v3"

# Configuration keys
CONF_AUTH_MODE: Final = "auth_mode"
CONF_REGION: Final = "region"
CONF_ORGANIZATION_ID: Final = "organization_id"
CONF_ORGANIZATION_NAME: Final = "organization_name"
CONF_CURRENCY_CODE: Final = "currency_code"
CONF_GRANT_TYPE_CHOICE: Final = "credential_kind"
CONF_CREDENTIAL_VALUE: Final = "credential_value"

AUTH_MODE_OAUTH2: Final = "oauth2"
AUTH_MODE_SELF_CLIENT: Final = "self_client"

CREDENTIAL_KIND_GRANT_CODE: Final = "grant_code"
CREDENTIAL_KIND_REFRESH_TOKEN: Final = "refresh_token"

# Options keys
CONF_SCAN_INTERVAL_MINUTES: Final = "scan_interval_minutes"
CONF_ENABLED_MODULES: Final = "enabled_modules"

DEFAULT_SCAN_INTERVAL_MINUTES: Final = 30
MIN_SCAN_INTERVAL_MINUTES: Final = 5
MAX_SCAN_INTERVAL_MINUTES: Final = 720
DEFAULT_SCAN_INTERVAL: Final = timedelta(minutes=DEFAULT_SCAN_INTERVAL_MINUTES)

# Coordinator concurrency ceiling (Zoho Free tier allows max 5 concurrent calls)
MAX_CONCURRENT_REQUESTS: Final = 3
DEFAULT_PAGE_SIZE: Final = 200
MAX_PAGINATION_PAGES: Final = 10
REQUEST_TIMEOUT_SECONDS: Final = 30
TOKEN_EXPIRY_BUFFER_SECONDS: Final = 30

# Pluggable module identifiers
MODULE_INVOICES: Final = "invoices"
MODULE_BILLS: Final = "bills"
MODULE_BANKING: Final = "banking"
MODULE_EXPENSES: Final = "expenses"
MODULE_CONTACTS: Final = "contacts"

ALL_MODULES: Final[tuple[str, ...]] = (
    MODULE_INVOICES,
    MODULE_BILLS,
    MODULE_BANKING,
    MODULE_EXPENSES,
    MODULE_CONTACTS,
)

DEFAULT_ENABLED_MODULES: Final[tuple[str, ...]] = (
    MODULE_INVOICES,
    MODULE_BILLS,
    MODULE_BANKING,
    MODULE_EXPENSES,
    MODULE_CONTACTS,
)

# Least-privilege read-only Zoho Books OAuth 2.0 scopes
SCOPE_SETTINGS_READ: Final = "ZohoBooks.settings.READ"
SCOPE_INVOICES_READ: Final = "ZohoBooks.invoices.READ"
SCOPE_BILLS_READ: Final = "ZohoBooks.bills.READ"
SCOPE_BANKING_READ: Final = "ZohoBooks.banking.READ"
SCOPE_EXPENSES_READ: Final = "ZohoBooks.expenses.READ"
SCOPE_CONTACTS_READ: Final = "ZohoBooks.contacts.READ"

OAUTH_SCOPES: Final[tuple[str, ...]] = (
    SCOPE_SETTINGS_READ,
    SCOPE_INVOICES_READ,
    SCOPE_BILLS_READ,
    SCOPE_BANKING_READ,
    SCOPE_EXPENSES_READ,
    SCOPE_CONTACTS_READ,
)
OAUTH_SCOPE_STRING: Final = ",".join(OAUTH_SCOPES)


@dataclass(frozen=True, kw_only=True)
class ZohoRegionConfig:
    """Regional endpoints for a Zoho data center."""

    code: str
    label: str
    accounts_url: str
    api_domain: str
    web_domain: str

    @property
    def authorize_url(self) -> str:
        """Return OAuth 2.0 authorization endpoint."""
        return f"{self.accounts_url}/oauth/v2/auth"

    @property
    def token_url(self) -> str:
        """Return OAuth 2.0 token endpoint."""
        return f"{self.accounts_url}/oauth/v2/token"


DEFAULT_REGION: Final = "us"

ZOHO_REGIONS: Final[dict[str, ZohoRegionConfig]] = {
    "us": ZohoRegionConfig(
        code="us",
        label="United States (.com)",
        accounts_url="https://accounts.zoho.com",
        api_domain="https://www.zohoapis.com",
        web_domain="https://books.zoho.com",
    ),
    "eu": ZohoRegionConfig(
        code="eu",
        label="Europe (.eu)",
        accounts_url="https://accounts.zoho.eu",
        api_domain="https://www.zohoapis.eu",
        web_domain="https://books.zoho.eu",
    ),
    "in": ZohoRegionConfig(
        code="in",
        label="India (.in)",
        accounts_url="https://accounts.zoho.in",
        api_domain="https://www.zohoapis.in",
        web_domain="https://books.zoho.in",
    ),
    "uk": ZohoRegionConfig(
        code="uk",
        label="United Kingdom (.uk)",
        accounts_url="https://accounts.zoho.uk",
        api_domain="https://www.zohoapis.uk",
        web_domain="https://books.zoho.uk",
    ),
    "au": ZohoRegionConfig(
        code="au",
        label="Australia (.com.au)",
        accounts_url="https://accounts.zoho.com.au",
        api_domain="https://www.zohoapis.com.au",
        web_domain="https://books.zoho.com.au",
    ),
    "ca": ZohoRegionConfig(
        code="ca",
        label="Canada (.ca)",
        accounts_url="https://accounts.zohocloud.ca",
        api_domain="https://www.zohoapis.ca",
        web_domain="https://books.zoho.ca",
    ),
    "jp": ZohoRegionConfig(
        code="jp",
        label="Japan (.jp)",
        accounts_url="https://accounts.zoho.jp",
        api_domain="https://www.zohoapis.jp",
        web_domain="https://books.zoho.jp",
    ),
    "sa": ZohoRegionConfig(
        code="sa",
        label="Saudi Arabia (.sa)",
        accounts_url="https://accounts.zoho.sa",
        api_domain="https://www.zohoapis.sa",
        web_domain="https://books.zoho.sa",
    ),
    "ae": ZohoRegionConfig(
        code="ae",
        label="United Arab Emirates (.ae)",
        accounts_url="https://accounts.zoho.ae",
        api_domain="https://www.zohoapis.ae",
        web_domain="https://books.zoho.ae",
    ),
    "cn": ZohoRegionConfig(
        code="cn",
        label="China (.com.cn)",
        accounts_url="https://accounts.zoho.com.cn",
        api_domain="https://www.zohoapis.com.cn",
        web_domain="https://books.zoho.com.cn",
    ),
}

ZOHO_CONSOLE_URL: Final = "https://api-console.zoho.com/"
