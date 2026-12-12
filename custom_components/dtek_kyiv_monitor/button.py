"""Button platform for Yasno Monitor."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import YasnoMonitorConfigEntry
from .const import MODE_ADDRESS
from .coordinator import YasnoMonitorCoordinator
from .entity import YasnoMonitorEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Yasno Monitor manual action buttons."""
    coordinator = entry.runtime_data
    entities: list[ButtonEntity] = [YasnoRefreshScheduleButton(coordinator)]
    if coordinator.mode == MODE_ADDRESS:
        entities.append(YasnoRecheckAddressButton(coordinator))
    async_add_entities(entities)


class YasnoRefreshScheduleButton(YasnoMonitorEntity, ButtonEntity):
    """Force immediate schedule poll from Yasno API."""

    _attr_translation_key = "refresh_schedule"
    _attr_icon = "mdi:calendar-refresh"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: YasnoMonitorCoordinator) -> None:
        super().__init__(coordinator, "refresh_schedule")

    async def async_press(self) -> None:
        await self.coordinator.async_request_refresh()


class YasnoRecheckAddressButton(YasnoMonitorEntity, ButtonEntity):
    """Force immediate text address lookup and group re-verification."""

    _attr_translation_key = "recheck_address"
    _attr_icon = "mdi:home-search-outline"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: YasnoMonitorCoordinator) -> None:
        super().__init__(coordinator, "recheck_address")

    async def async_press(self) -> None:
        await self.coordinator.async_recheck_address_now()
