"""Base entity for DTEK Kyiv Monitor."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MODE_ADDRESS, NAME
from .coordinator import YasnoMonitorCoordinator
from .i18n import tr


class YasnoMonitorEntity(CoordinatorEntity[YasnoMonitorCoordinator]):
    """Common base class with address-stable unique IDs."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: YasnoMonitorCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        # Intentionally exclude group number from unique_id so automatic group
        # migrations never orphan entities or create _2 duplicates.
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        model = (
            tr(coordinator.lang, "mode_address_model", provider=coordinator.provider_name)
            if coordinator.mode == MODE_ADDRESS
            else tr(
                coordinator.lang,
                "mode_group_model",
                provider=coordinator.provider_name,
                group=coordinator.group,
            )
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title or NAME,
            manufacturer="DTEK",
            model=model,
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://www.dtek-kem.com.ua/ua/shutdowns",
        )
