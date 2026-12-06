"""Declarative sensor platform for Zoho Books."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from .const import (
    MODULE_BANKING,
    MODULE_BILLS,
    MODULE_CONTACTS,
    MODULE_EXPENSES,
    MODULE_INVOICES,
)
from .coordinator import ZohoBooksConfigEntry, ZohoBooksDataUpdateCoordinator
from .entity import ZohoBooksBankAccountEntity, ZohoBooksEntity
from .models import BankAccountSnapshot, ZohoBooksSnapshot


def _org_currency(snapshot: ZohoBooksSnapshot) -> str:
    """Return ISO 4217 currency code of the organization."""
    return snapshot.organization.currency_code


@dataclass(frozen=True, kw_only=True)
class ZohoBooksSensorEntityDescription(SensorEntityDescription):
    """Describe a Zoho Books organization sensor."""

    module: str
    value_fn: Callable[[ZohoBooksSnapshot], StateType | Decimal]
    unit_fn: Callable[[ZohoBooksSnapshot], str | None] | None = None
    precision_fn: Callable[[ZohoBooksSnapshot], int | None] | None = None
    extra_attrs_fn: Callable[[ZohoBooksSnapshot], dict[str, Any]] | None = None
    last_reset_fn: Callable[[ZohoBooksSnapshot], datetime | None] | None = None


@dataclass(frozen=True, kw_only=True)
class ZohoBooksBankAccountSensorEntityDescription(SensorEntityDescription):
    """Describe a Zoho Books per-bank-account sensor."""

    value_fn: Callable[[ZohoBooksSnapshot, BankAccountSnapshot], StateType | Decimal]
    unit_fn: Callable[[ZohoBooksSnapshot, BankAccountSnapshot], str | None] | None = None
    precision_fn: Callable[[ZohoBooksSnapshot, BankAccountSnapshot], int | None] | None = None
    extra_attrs_fn: Callable[[ZohoBooksSnapshot, BankAccountSnapshot], dict[str, Any]] | None = None


def _org_precision(snapshot: ZohoBooksSnapshot) -> int:
    """Return configured price precision of the organization."""
    return snapshot.organization.price_precision


ORGANIZATION_SENSORS: tuple[ZohoBooksSensorEntityDescription, ...] = (
    # Accounts Receivable (Invoices)
    ZohoBooksSensorEntityDescription(
        key="outstanding_receivables",
        translation_key="outstanding_receivables",
        module=MODULE_INVOICES,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.invoices.unpaid_total if snap.invoices else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "unpaid_invoices_count": snap.invoices.unpaid_count,
            }
            if snap.invoices
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="overdue_receivables",
        translation_key="overdue_receivables",
        module=MODULE_INVOICES,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.invoices.overdue_total if snap.invoices else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "overdue_invoices_count": snap.invoices.overdue_count,
            }
            if snap.invoices
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="unpaid_invoices_count",
        translation_key="unpaid_invoices_count",
        module=MODULE_INVOICES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snap: snap.invoices.unpaid_count if snap.invoices else None,
    ),
    ZohoBooksSensorEntityDescription(
        key="overdue_invoices_count",
        translation_key="overdue_invoices_count",
        module=MODULE_INVOICES,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snap: snap.invoices.overdue_count if snap.invoices else None,
    ),
    ZohoBooksSensorEntityDescription(
        key="draft_invoices_count",
        translation_key="draft_invoices_count",
        module=MODULE_INVOICES,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda snap: snap.invoices.draft_count if snap.invoices else None,
    ),
    # Accounts Payable (Bills)
    ZohoBooksSensorEntityDescription(
        key="outstanding_payables",
        translation_key="outstanding_payables",
        module=MODULE_BILLS,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.bills.open_total if snap.bills else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "open_bills_count": snap.bills.open_count,
            }
            if snap.bills
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="overdue_payables",
        translation_key="overdue_payables",
        module=MODULE_BILLS,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.bills.overdue_total if snap.bills else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "overdue_bills_count": snap.bills.overdue_count,
            }
            if snap.bills
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="open_bills_count",
        translation_key="open_bills_count",
        module=MODULE_BILLS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snap: snap.bills.open_count if snap.bills else None,
    ),
    ZohoBooksSensorEntityDescription(
        key="overdue_bills_count",
        translation_key="overdue_bills_count",
        module=MODULE_BILLS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snap: snap.bills.overdue_count if snap.bills else None,
    ),
    # Banking Aggregate
    ZohoBooksSensorEntityDescription(
        key="total_cash_balance",
        translation_key="total_cash_balance",
        module=MODULE_BANKING,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.banking.total_cash_balance if snap.banking else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "active_accounts_count": len(snap.banking.accounts),
            }
            if snap.banking
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="uncategorized_transactions_count",
        translation_key="uncategorized_transactions_count",
        module=MODULE_BANKING,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snap: (
            snap.banking.uncategorized_transactions_count if snap.banking else None
        ),
    ),
    # Expenses
    ZohoBooksSensorEntityDescription(
        key="expenses_this_month",
        translation_key="expenses_this_month",
        module=MODULE_EXPENSES,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        last_reset_fn=lambda snap: snap.month_start,
        value_fn=lambda snap: snap.expenses.mtd_total if snap.expenses else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "expenses_count": snap.expenses.mtd_count,
                "period_start": snap.expenses.period_start_iso,
            }
            if snap.expenses
            else {}
        ),
    ),
    ZohoBooksSensorEntityDescription(
        key="unbilled_expenses",
        translation_key="unbilled_expenses",
        module=MODULE_EXPENSES,
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        entity_registry_enabled_default=False,
        unit_fn=_org_currency,
        precision_fn=_org_precision,
        value_fn=lambda snap: snap.expenses.unbilled_total if snap.expenses else None,
        extra_attrs_fn=lambda snap: (
            {
                "currency_symbol": snap.organization.currency_symbol,
                "unbilled_count": snap.expenses.unbilled_count,
            }
            if snap.expenses
            else {}
        ),
    ),
    # Contacts
    ZohoBooksSensorEntityDescription(
        key="active_customers_count",
        translation_key="active_customers_count",
        module=MODULE_CONTACTS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda snap: snap.contacts.active_customers_count if snap.contacts else None,
    ),
    ZohoBooksSensorEntityDescription(
        key="active_vendors_count",
        translation_key="active_vendors_count",
        module=MODULE_CONTACTS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda snap: snap.contacts.active_vendors_count if snap.contacts else None,
    ),
)


BANK_ACCOUNT_SENSORS: tuple[ZohoBooksBankAccountSensorEntityDescription, ...] = (
    ZohoBooksBankAccountSensorEntityDescription(
        key="bank_account_balance",
        translation_key="bank_account_balance",
        device_class=SensorDeviceClass.MONETARY,
        state_class=SensorStateClass.TOTAL,
        unit_fn=lambda _snap, account: account.currency_code,
        precision_fn=lambda snap, _account: snap.organization.price_precision,
        value_fn=lambda _snap, account: account.balance,
        extra_attrs_fn=lambda snap, account: {
            "account_type": account.account_type,
            "bank_name": account.bank_name,
            "base_currency_balance": str(account.bcy_balance),
            "base_currency_code": snap.organization.currency_code,
            "bank_statement_balance": str(account.bank_balance),
            "is_primary_account": account.is_primary_account,
            "masked_account_number": account.masked_account_number,
        },
    ),
    ZohoBooksBankAccountSensorEntityDescription(
        key="bank_account_uncategorized_transactions",
        translation_key="bank_account_uncategorized_transactions",
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda _snap, account: account.uncategorized_transactions,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZohoBooksConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Zoho Books organization and dynamic bank account sensors."""
    del hass
    coordinator = entry.runtime_data.coordinator
    enabled_modules = coordinator.enabled_modules

    entities: list[SensorEntity] = [
        ZohoBooksOrganizationSensor(coordinator, description)
        for description in ORGANIZATION_SENSORS
        if description.module in enabled_modules
    ]

    known_account_ids: set[str] = set()
    if MODULE_BANKING in enabled_modules and coordinator.data.banking is not None:
        for account_id in coordinator.data.banking.accounts:
            known_account_ids.add(account_id)
            entities.extend(
                ZohoBooksBankAccountSensor(coordinator, account_id, description)
                for description in BANK_ACCOUNT_SENSORS
            )

    async_add_entities(entities)

    if MODULE_BANKING in enabled_modules:

        @callback
        def _async_discover_new_bank_accounts() -> None:
            banking = coordinator.data.banking
            if banking is None:
                return
            new_entities: list[SensorEntity] = []
            for account_id in banking.accounts:
                if account_id in known_account_ids:
                    continue
                known_account_ids.add(account_id)
                new_entities.extend(
                    ZohoBooksBankAccountSensor(coordinator, account_id, description)
                    for description in BANK_ACCOUNT_SENSORS
                )
            if new_entities:
                async_add_entities(new_entities)

        entry.async_on_unload(coordinator.async_add_listener(_async_discover_new_bank_accounts))


class ZohoBooksOrganizationSensor(ZohoBooksEntity, SensorEntity):
    """Sensor exposing an organization-level Zoho Books metric."""

    entity_description: ZohoBooksSensorEntityDescription

    def __init__(
        self,
        coordinator: ZohoBooksDataUpdateCoordinator,
        description: ZohoBooksSensorEntityDescription,
    ) -> None:
        """Initialize the organization sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        org_id = coordinator.data.organization.organization_id
        self._attr_unique_id = f"{org_id}_{description.key}"
        if description.precision_fn is not None:
            precision = description.precision_fn(coordinator.data)
            if precision is not None:
                self._attr_suggested_display_precision = precision

    @property
    def available(self) -> bool:
        """Return True when coordinator succeeded and module scope is available."""
        return (
            super().available
            and self.entity_description.module not in self.coordinator.data.unavailable_modules
        )

    @property
    def native_value(self) -> StateType | Decimal:
        """Return sensor state."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return dynamic currency unit or static unit."""
        if self.entity_description.unit_fn is not None:
            return self.entity_description.unit_fn(self.coordinator.data)
        return self.entity_description.native_unit_of_measurement

    @property
    def last_reset(self) -> datetime | None:
        """Return last reset timestamp for period-bound monetary totals."""
        if self.entity_description.last_reset_fn is not None:
            return self.entity_description.last_reset_fn(self.coordinator.data)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes when configured."""
        if self.entity_description.extra_attrs_fn is not None:
            return self.entity_description.extra_attrs_fn(self.coordinator.data)
        return None


class ZohoBooksBankAccountSensor(ZohoBooksBankAccountEntity, SensorEntity):
    """Sensor exposing a metric for a single active Zoho Books bank/card account."""

    entity_description: ZohoBooksBankAccountSensorEntityDescription

    def __init__(
        self,
        coordinator: ZohoBooksDataUpdateCoordinator,
        account_id: str,
        description: ZohoBooksBankAccountSensorEntityDescription,
    ) -> None:
        """Initialize the bank account sensor."""
        super().__init__(coordinator, account_id)
        self.entity_description = description
        org_id = coordinator.data.organization.organization_id
        self._attr_unique_id = f"{org_id}_{account_id}_{description.key}"
        account = self._account_snapshot
        if account is not None and description.precision_fn is not None:
            precision = description.precision_fn(coordinator.data, account)
            if precision is not None:
                self._attr_suggested_display_precision = precision

    @property
    def available(self) -> bool:
        """Return True when account remains active and banking module succeeded."""
        account = self._account_snapshot
        return (
            super().available
            and MODULE_BANKING not in self.coordinator.data.unavailable_modules
            and account is not None
            and account.is_active
        )

    @property
    def native_value(self) -> StateType | Decimal:
        """Return sensor state for this bank account."""
        account = self._account_snapshot
        if account is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data, account)

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Return account currency code or static unit."""
        account = self._account_snapshot
        if account is not None and self.entity_description.unit_fn is not None:
            return self.entity_description.unit_fn(self.coordinator.data, account)
        return self.entity_description.native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return safe account metadata."""
        account = self._account_snapshot
        if account is not None and self.entity_description.extra_attrs_fn is not None:
            return self.entity_description.extra_attrs_fn(
                self.coordinator.data,
                account,
            )
        return None
