"""Binary sensor platform for Yasno Monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import YasnoMonitorConfigEntry
from .coordinator import YasnoMonitorCoordinator
from .entity import YasnoMonitorEntity
from .models import ScheduleSnapshot


@dataclass(frozen=True, kw_only=True)
class YasnoMonitorBinarySensorDescription(BinarySensorEntityDescription):
    """Describe a Yasno Monitor binary sensor."""

    is_on_fn: Callable[[ScheduleSnapshot], bool | None]


BINARY_SENSORS: tuple[YasnoMonitorBinarySensorDescription, ...] = (
    YasnoMonitorBinarySensorDescription(
        key="power_scheduled",
        translation_key="power_scheduled",
        device_class=BinarySensorDeviceClass.POWER,
        is_on_fn=lambda s: s.power_scheduled,
    ),
    YasnoMonitorBinarySensorDescription(
        key="emergency_outages",
        translation_key="emergency_outages",
        device_class=BinarySensorDeviceClass.PROBLEM,
        icon="mdi:alert-octagon-outline",
        is_on_fn=lambda s: s.emergency_outages,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Yasno Monitor binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        YasnoMonitorBinarySensor(coordinator, description)
        for description in BINARY_SENSORS
    )


class YasnoMonitorBinarySensor(YasnoMonitorEntity, BinarySensorEntity):
    """Binary sensor for scheduled power and emergency shutdown state."""

    entity_description: YasnoMonitorBinarySensorDescription

    def __init__(
        self,
        coordinator: YasnoMonitorCoordinator,
        description: YasnoMonitorBinarySensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return self.coordinator.data is not None

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.entity_description.is_on_fn(self.coordinator.data)
