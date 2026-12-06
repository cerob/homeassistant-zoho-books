"""Pluggable module collectors for Zoho Books resources."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from .api import ZohoBooksClient
from .const import (
    MODULE_BANKING,
    MODULE_BILLS,
    MODULE_CONTACTS,
    MODULE_EXPENSES,
    MODULE_INVOICES,
    SCOPE_BANKING_READ,
    SCOPE_BILLS_READ,
    SCOPE_CONTACTS_READ,
    SCOPE_EXPENSES_READ,
    SCOPE_INVOICES_READ,
)
from .models import (
    BankAccountSnapshot,
    BankingSnapshot,
    BillsSnapshot,
    ContactsSnapshot,
    ExpensesSnapshot,
    InvoicesSnapshot,
    OrganizationSummary,
)

CollectorFn = Callable[[ZohoBooksClient, OrganizationSummary, datetime], Awaitable[Any]]


@dataclass(frozen=True, kw_only=True)
class ModuleCollector:
    """Registration entry for a Zoho Books domain collector."""

    key: str
    required_scope: str
    enabled_by_default: bool
    collect: CollectorFn


def parse_decimal(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    """Parse API numeric or string values into Decimal safely."""
    if value is None or isinstance(value, bool):
        return default
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return default
        try:
            return Decimal(cleaned)
        except InvalidOperation:
            return default
    return default


def quantize_currency(amount: Decimal, precision: int = 2) -> Decimal:
    """Round Decimal monetary value to organization price precision."""
    exponent = Decimal("1") if precision <= 0 else Decimal(f"1.{'0' * precision}")
    return amount.quantize(exponent, rounding=ROUND_HALF_UP)


def to_base_currency(
    row: Mapping[str, Any],
    *,
    amount_field: str,
    bcy_field: str | None,
    organization: OrganizationSummary,
) -> Decimal:
    """Extract row amount normalized to the organization's base currency."""
    if bcy_field and row.get(bcy_field) not in (None, ""):
        return quantize_currency(
            parse_decimal(row.get(bcy_field)),
            organization.price_precision,
        )

    raw_amount = parse_decimal(row.get(amount_field))
    row_currency = str(row.get("currency_code") or organization.currency_code).strip().upper()
    if row_currency and row_currency != organization.currency_code:
        rate = parse_decimal(row.get("exchange_rate"), default=Decimal("1"))
        if rate > Decimal("0"):
            raw_amount = raw_amount * rate

    return quantize_currency(raw_amount, organization.price_precision)


def mask_account_number(raw_number: Any) -> str | None:
    """Mask bank or card account numbers to last four characters only."""
    if not isinstance(raw_number, str):
        return None
    cleaned = raw_number.strip()
    if not cleaned:
        return None
    if len(cleaned) <= 4:
        return f"****{cleaned}"
    return f"****{cleaned[-4:]}"


def _is_overdue(row: Mapping[str, Any], today_iso: str) -> bool:
    """Return True if document status is overdue or due_date has passed."""
    status = str(row.get("status") or "").strip().lower()
    if status == "overdue":
        return True
    due_date = str(row.get("due_date") or "").strip()
    if len(due_date) == 10 and due_date[:4].isdigit():
        try:
            date.fromisoformat(due_date)
        except ValueError:
            return False
        return due_date < today_iso
    return False


async def async_collect_invoices(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> InvoicesSnapshot:
    """Collect unpaid, overdue, and draft invoice metrics."""
    today_iso = now.date().isoformat()
    unpaid_rows, draft_rows = await asyncio.gather(
        client.async_list_all("/invoices", "invoices", params={"status": "unpaid"}),
        client.async_list_all("/invoices", "invoices", params={"status": "draft"}),
    )

    unpaid_total = Decimal("0")
    overdue_total = Decimal("0")
    unpaid_count = 0
    overdue_count = 0

    for row in unpaid_rows:
        status = str(row.get("status") or "").strip().lower()
        if status in {"draft", "void", "paid"}:
            continue
        balance = to_base_currency(
            row,
            amount_field="balance",
            bcy_field="bcy_balance",
            organization=organization,
        )
        if balance <= Decimal("0"):
            continue
        unpaid_count += 1
        unpaid_total += balance
        if _is_overdue(row, today_iso):
            overdue_count += 1
            overdue_total += balance

    return InvoicesSnapshot(
        unpaid_total=quantize_currency(unpaid_total, organization.price_precision),
        overdue_total=quantize_currency(overdue_total, organization.price_precision),
        unpaid_count=unpaid_count,
        overdue_count=overdue_count,
        draft_count=len(draft_rows),
    )


async def async_collect_bills(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> BillsSnapshot:
    """Collect open and overdue vendor bill metrics."""
    today_iso = now.date().isoformat()
    open_rows, overdue_rows, partial_rows = await asyncio.gather(
        client.async_list_all("/bills", "bills", params={"filter_by": "Status.Open"}),
        client.async_list_all("/bills", "bills", params={"filter_by": "Status.Overdue"}),
        client.async_list_all("/bills", "bills", params={"filter_by": "Status.PartiallyPaid"}),
    )

    deduped: dict[str, dict[str, Any]] = {}
    for idx, row in enumerate((*open_rows, *overdue_rows, *partial_rows)):
        bill_id = str(row.get("bill_id") or f"idx_{idx}")
        deduped[bill_id] = row

    open_total = Decimal("0")
    overdue_total = Decimal("0")
    open_count = 0
    overdue_count = 0

    for row in deduped.values():
        status = str(row.get("status") or "").strip().lower()
        if status in {"draft", "void", "paid"}:
            continue
        balance = to_base_currency(
            row,
            amount_field="balance",
            bcy_field="bcy_balance",
            organization=organization,
        )
        if balance <= Decimal("0"):
            continue
        open_count += 1
        open_total += balance
        if _is_overdue(row, today_iso):
            overdue_count += 1
            overdue_total += balance

    return BillsSnapshot(
        open_total=quantize_currency(open_total, organization.price_precision),
        overdue_total=quantize_currency(overdue_total, organization.price_precision),
        open_count=open_count,
        overdue_count=overdue_count,
    )


async def async_collect_banking(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> BankingSnapshot:
    """Collect active bank and credit card accounts plus aggregate cash balance."""
    del now
    rows = await client.async_list_all(
        "/bankaccounts",
        "bankaccounts",
        params={"filter_by": "Status.Active"},
    )

    accounts: dict[str, BankAccountSnapshot] = {}
    total_cash = Decimal("0")
    uncategorized_total = 0

    for row in rows:
        account_id = str(row.get("account_id") or "").strip()
        if not account_id:
            continue
        is_active = bool(row.get("is_active", True))
        if not is_active:
            continue

        account_type = str(row.get("account_type") or "bank").strip().lower()
        currency_code = str(row.get("currency_code") or organization.currency_code).strip().upper()
        raw_precision = row.get("price_precision", organization.price_precision)
        try:
            acct_precision = max(0, min(6, int(raw_precision)))
        except TypeError, ValueError:
            acct_precision = organization.price_precision

        balance = quantize_currency(parse_decimal(row.get("balance")), acct_precision)
        bank_balance = quantize_currency(parse_decimal(row.get("bank_balance")), acct_precision)
        bcy_balance = to_base_currency(
            row,
            amount_field="balance",
            bcy_field="bcy_balance",
            organization=organization,
        )

        try:
            uncategorized = max(0, int(row.get("uncategorized_transactions") or 0))
        except TypeError, ValueError:
            uncategorized = 0

        bank_name_raw = row.get("bank_name")
        bank_name = (
            bank_name_raw.strip()
            if isinstance(bank_name_raw, str) and bank_name_raw.strip()
            else None
        )

        snapshot = BankAccountSnapshot(
            account_id=account_id,
            account_name=str(row.get("account_name") or f"Account {account_id}").strip(),
            account_type=account_type,
            currency_code=currency_code,
            balance=balance,
            bcy_balance=bcy_balance,
            bank_balance=bank_balance,
            uncategorized_transactions=uncategorized,
            is_active=is_active,
            is_primary_account=bool(row.get("is_primary_account", False)),
            bank_name=bank_name,
            masked_account_number=mask_account_number(row.get("account_number")),
        )
        accounts[account_id] = snapshot
        uncategorized_total += uncategorized
        if account_type in {"bank", "cash"}:
            total_cash += bcy_balance

    return BankingSnapshot(
        total_cash_balance=quantize_currency(total_cash, organization.price_precision),
        uncategorized_transactions_count=uncategorized_total,
        accounts=accounts,
    )


async def async_collect_expenses(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> ExpensesSnapshot:
    """Collect month-to-date and unbilled expense totals."""
    today = now.date()
    month_start = today.replace(day=1)
    month_start_iso = month_start.isoformat()
    today_iso = today.isoformat()

    mtd_rows, unbilled_rows = await asyncio.gather(
        client.async_list_all(
            "/expenses",
            "expenses",
            params={"date_start": month_start_iso, "date_end": today_iso},
        ),
        client.async_list_all(
            "/expenses",
            "expenses",
            params={"filter_by": "Status.Unbilled"},
        ),
    )

    mtd_total = Decimal("0")
    for row in mtd_rows:
        mtd_total += to_base_currency(
            row,
            amount_field="total",
            bcy_field="bcy_total",
            organization=organization,
        )

    unbilled_total = Decimal("0")
    for row in unbilled_rows:
        unbilled_total += to_base_currency(
            row,
            amount_field="total",
            bcy_field="bcy_total",
            organization=organization,
        )

    return ExpensesSnapshot(
        mtd_total=quantize_currency(mtd_total, organization.price_precision),
        mtd_count=len(mtd_rows),
        unbilled_total=quantize_currency(unbilled_total, organization.price_precision),
        unbilled_count=len(unbilled_rows),
        period_start_iso=month_start_iso,
    )


async def async_collect_contacts(
    client: ZohoBooksClient,
    organization: OrganizationSummary,
    now: datetime,
) -> ContactsSnapshot:
    """Collect active customer and vendor counts."""
    del organization, now
    customers, vendors = await asyncio.gather(
        client.async_list_all(
            "/contacts",
            "contacts",
            params={"contact_type": "customer", "filter_by": "Status.Active"},
        ),
        client.async_list_all(
            "/contacts",
            "contacts",
            params={"contact_type": "vendor", "filter_by": "Status.Active"},
        ),
    )
    return ContactsSnapshot(
        active_customers_count=len(customers),
        active_vendors_count=len(vendors),
    )


COLLECTOR_REGISTRY: tuple[ModuleCollector, ...] = (
    ModuleCollector(
        key=MODULE_INVOICES,
        required_scope=SCOPE_INVOICES_READ,
        enabled_by_default=True,
        collect=async_collect_invoices,
    ),
    ModuleCollector(
        key=MODULE_BILLS,
        required_scope=SCOPE_BILLS_READ,
        enabled_by_default=True,
        collect=async_collect_bills,
    ),
    ModuleCollector(
        key=MODULE_BANKING,
        required_scope=SCOPE_BANKING_READ,
        enabled_by_default=True,
        collect=async_collect_banking,
    ),
    ModuleCollector(
        key=MODULE_EXPENSES,
        required_scope=SCOPE_EXPENSES_READ,
        enabled_by_default=True,
        collect=async_collect_expenses,
    ),
    ModuleCollector(
        key=MODULE_CONTACTS,
        required_scope=SCOPE_CONTACTS_READ,
        enabled_by_default=True,
        collect=async_collect_contacts,
    ),
)

COLLECTORS_BY_KEY: dict[str, ModuleCollector] = {
    collector.key: collector for collector in COLLECTOR_REGISTRY
}
