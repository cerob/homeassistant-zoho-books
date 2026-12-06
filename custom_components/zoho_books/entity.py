"""Base CoordinatorEntity classes for Zoho Books."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .auth import get_region_config
from .const import CONF_REGION, DEFAULT_REGION, DOMAIN, MANUFACTURER
from .coordinator import ZohoBooksDataUpdateCoordinator
from .models import BankAccountSnapshot


class ZohoBooksEntity(CoordinatorEntity[ZohoBooksDataUpdateCoordinator]):
    """Base entity bound to a Zoho Books organization."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ZohoBooksDataUpdateCoordinator) -> None:
        """Initialize organization entity."""
        super().__init__(coordinator)
        org = coordinator.data.organization
        region_code = str(coordinator.config_entry.data.get(CONF_REGION, DEFAULT_REGION))
        region_cfg = get_region_config(region_code)
        model = f"Zoho Books ({org.plan_name.title()})" if org.plan_name else "Zoho Books"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, org.organization_id)},
            entry_type=DeviceEntryType.SERVICE,
            manufacturer=MANUFACTURER,
            name=org.name,
            model=model,
            configuration_url=f"{region_cfg.web_domain}/app/{org.organization_id}",
        )


class ZohoBooksBankAccountEntity(ZohoBooksEntity):
    """Base entity bound to an individual Zoho Books bank or credit card account."""

    def __init__(
        self,
        coordinator: ZohoBooksDataUpdateCoordinator,
        account_id: str,
    ) -> None:
        """Initialize bank account entity."""
        super().__init__(coordinator)
        self._account_id = account_id
        org = coordinator.data.organization
        region_code = str(coordinator.config_entry.data.get(CONF_REGION, DEFAULT_REGION))
        region_cfg = get_region_config(region_code)
        account = self._account_snapshot
        account_name = account.account_name if account is not None else f"Account {account_id}"
        manufacturer = (
            account.bank_name if account is not None and account.bank_name else MANUFACTURER
        )
        model = (
            _format_account_type(account.account_type) if account is not None else "Bank Account"
        )

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{org.organization_id}_{account_id}")},
            via_device_id=coordinator.config_entry.runtime_data.organization_device_id,
            entry_type=DeviceEntryType.SERVICE,
            manufacturer=manufacturer,
            name=account_name,
            model=model,
            configuration_url=f"{region_cfg.web_domain}/app/{org.organization_id}",
        )

    @property
    def _account_snapshot(self) -> BankAccountSnapshot | None:
        """Return latest BankAccountSnapshot for this entity's account_id."""
        banking = self.coordinator.data.banking
        if banking is None:
            return None
        return banking.accounts.get(self._account_id)


def _format_account_type(account_type: str) -> str:
    """Convert Zoho account_type slug into a clean model label."""
    normalized = account_type.replace("_", " ").strip()
    return normalized.title() if normalized else "Bank Account"
