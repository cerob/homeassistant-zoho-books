"""Immutable snapshot models for Zoho Books coordinator data."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, TypeVar

from .const import (
    MODULE_BANKING,
    MODULE_BILLS,
    MODULE_CONTACTS,
    MODULE_EXPENSES,
    MODULE_INVOICES,
)

_SectionT = TypeVar("_SectionT")


@dataclass(frozen=True, kw_only=True)
class OrganizationSummary:
    """Metadata for the tracked Zoho Books organization."""

    organization_id: str
    name: str
    currency_code: str
    currency_symbol: str
    price_precision: int = 2
    plan_name: str | None = None
    time_zone: str | None = None
    email: str | None = None
    is_default_org: bool = False

    @classmethod
    def from_api(cls, payload: Mapping[str, Any]) -> OrganizationSummary:
        """Build OrganizationSummary from a GET /organizations item."""
        raw_precision = payload.get("price_precision", 2)
        try:
            precision = max(0, min(6, int(raw_precision)))
        except TypeError, ValueError:
            precision = 2

        org_id = str(payload.get("organization_id", "")).strip()
        name = str(payload.get("name") or f"Organization {org_id}").strip()
        currency_code = str(payload.get("currency_code") or "USD").strip().upper()
        currency_symbol = str(payload.get("currency_symbol") or currency_code).strip()
        plan_name = _clean_optional_str(payload.get("plan_name"))
        time_zone = _clean_optional_str(payload.get("time_zone"))
        email = _clean_optional_str(payload.get("email"))

        return cls(
            organization_id=org_id,
            name=name,
            currency_code=currency_code,
            currency_symbol=currency_symbol,
            price_precision=precision,
            plan_name=plan_name,
            time_zone=time_zone,
            email=email,
            is_default_org=bool(payload.get("is_default_org", False)),
        )


@dataclass(frozen=True, kw_only=True)
class InvoicesSnapshot:
    """Aggregated accounts receivable figures in base currency."""

    unpaid_total: Decimal
    overdue_total: Decimal
    unpaid_count: int
    overdue_count: int
    draft_count: int


@dataclass(frozen=True, kw_only=True)
class BillsSnapshot:
    """Aggregated accounts payable figures in base currency."""

    open_total: Decimal
    overdue_total: Decimal
    open_count: int
    overdue_count: int


@dataclass(frozen=True, kw_only=True)
class BankAccountSnapshot:
    """State of a single active Zoho Books bank or credit card account."""

    account_id: str
    account_name: str
    account_type: str
    currency_code: str
    balance: Decimal
    bcy_balance: Decimal
    bank_balance: Decimal
    uncategorized_transactions: int
    is_active: bool
    is_primary_account: bool
    bank_name: str | None = None
    masked_account_number: str | None = None


@dataclass(frozen=True, kw_only=True)
class BankingSnapshot:
    """Aggregated banking figures plus individual active accounts."""

    total_cash_balance: Decimal
    uncategorized_transactions_count: int
    accounts: Mapping[str, BankAccountSnapshot]


@dataclass(frozen=True, kw_only=True)
class ExpensesSnapshot:
    """Month-to-date and unbilled expense totals in base currency."""

    mtd_total: Decimal
    mtd_count: int
    unbilled_total: Decimal
    unbilled_count: int
    period_start_iso: str


@dataclass(frozen=True, kw_only=True)
class ContactsSnapshot:
    """Counts of active customers and vendors."""

    active_customers_count: int
    active_vendors_count: int


@dataclass(frozen=True, kw_only=True)
class ZohoBooksSnapshot:
    """Complete point-in-time snapshot returned by the coordinator."""

    organization: OrganizationSummary
    fetched_at: datetime
    month_start: datetime
    sections: Mapping[str, Any] = field(default_factory=dict)
    unavailable_modules: frozenset[str] = field(default_factory=frozenset)

    def get_section(self, module: str, expected_type: type[_SectionT]) -> _SectionT | None:
        """Return typed collector output for a module if available."""
        value = self.sections.get(module)
        if isinstance(value, expected_type):
            return value
        return None

    @property
    def invoices(self) -> InvoicesSnapshot | None:
        """Return invoices snapshot when collected."""
        return self.get_section(MODULE_INVOICES, InvoicesSnapshot)

    @property
    def bills(self) -> BillsSnapshot | None:
        """Return bills snapshot when collected."""
        return self.get_section(MODULE_BILLS, BillsSnapshot)

    @property
    def banking(self) -> BankingSnapshot | None:
        """Return banking snapshot when collected."""
        return self.get_section(MODULE_BANKING, BankingSnapshot)

    @property
    def expenses(self) -> ExpensesSnapshot | None:
        """Return expenses snapshot when collected."""
        return self.get_section(MODULE_EXPENSES, ExpensesSnapshot)

    @property
    def contacts(self) -> ContactsSnapshot | None:
        """Return contacts snapshot when collected."""
        return self.get_section(MODULE_CONTACTS, ContactsSnapshot)


def _clean_optional_str(value: Any) -> str | None:
    """Return stripped non-empty string or None."""
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned or None
    return None
