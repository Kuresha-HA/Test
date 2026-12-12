"""Sensor platform for Yasno Monitor."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import YasnoMonitorConfigEntry
from .const import (
    STATE_CONNECTION_DEGRADED,
    STATE_CONNECTION_ERROR,
    STATE_CONNECTION_OK,
    STATE_ELECTRICITY_EMERGENCY,
    STATE_ELECTRICITY_NO_OUTAGES,
    STATE_ELECTRICITY_NORMAL,
    STATE_ELECTRICITY_OUTAGE,
    STATE_ELECTRICITY_UNKNOWN,
    STATE_STATUS_EMERGENCY_SHUTDOWNS,
    STATE_STATUS_NO_OUTAGES,
    STATE_STATUS_SCHEDULE_APPLIES,
    STATE_STATUS_UNKNOWN,
    STATE_STATUS_WAITING_FOR_SCHEDULE,
)
from .coordinator import YasnoMonitorCoordinator
from .entity import YasnoMonitorEntity
from .i18n import tr
from .models import ScheduleSnapshot


@dataclass(frozen=True, kw_only=True)
class YasnoMonitorSensorDescription(SensorEntityDescription):
    """Describe a Yasno Monitor sensor."""

    value_fn: Callable[[YasnoMonitorCoordinator, ScheduleSnapshot | None], StateType | datetime]
    attrs_fn: Callable[[YasnoMonitorCoordinator, ScheduleSnapshot | None], dict[str, Any]] | None = None
    uses_coordinator_directly: bool = False


def _electricity_attrs(
    coordinator: YasnoMonitorCoordinator,
    snap: ScheduleSnapshot | None,
) -> dict[str, Any]:
    if snap is None:
        return {}
    attrs: dict[str, Any] = {"schedule_source": coordinator.source_name}
    if snap.current_planned_event is not None:
        attrs["event_type"] = snap.current_planned_event.event_type
        attrs["event_start"] = snap.current_planned_event.start.isoformat()
        attrs["event_end"] = snap.current_planned_event.end.isoformat()
    return attrs


def _group_attrs(
    coordinator: YasnoMonitorCoordinator,
    snap: ScheduleSnapshot | None,
) -> dict[str, Any]:
    return {
        "mode": coordinator.mode,
        "region": coordinator.region_name,
        "provider": coordinator.provider_name,
        "address": coordinator.formatted_address,
        "schedule_source": coordinator.source_name,
        "dtek_line_ids": list(coordinator.house_group_ids),
        "schedule_ambiguities": dict(coordinator.schedule_ambiguities),
        "last_address_check": (
            coordinator.last_address_check.isoformat()
            if coordinator.last_address_check
            else None
        ),
    }


def _schedule_today_attrs(
    coordinator: YasnoMonitorCoordinator,
    snap: ScheduleSnapshot | None,
) -> dict[str, Any]:
    if snap is None:
        return {}
    return {
        "schedule_source": coordinator.source_name,
        "slots": snap.slots_today_formatted,
        "slots_count": len(snap.slots_today_formatted),
        "total_outage_hours": snap.total_outage_today_hours,
        "half_hours_48": snap.half_hours_today_48,
    }


def _schedule_tomorrow_attrs(
    coordinator: YasnoMonitorCoordinator,
    snap: ScheduleSnapshot | None,
) -> dict[str, Any]:
    if snap is None:
        return {}
    return {
        "schedule_source": coordinator.source_name,
        "slots": snap.slots_tomorrow_formatted,
        "slots_count": len(snap.slots_tomorrow_formatted),
        "total_outage_hours": snap.total_outage_tomorrow_hours,
        "half_hours_48": snap.half_hours_tomorrow_48,
    }


def _connection_attrs(
    coordinator: YasnoMonitorCoordinator,
    snap: ScheduleSnapshot | None,
) -> dict[str, Any]:
    return {
        "poll_count": coordinator.poll_count,
        "scan_interval_minutes": (
            int(coordinator.update_interval.total_seconds() // 60)
            if coordinator.update_interval
            else None
        ),
        "consecutive_failures": coordinator.consecutive_failures,
        "last_error": coordinator.last_error,
        "last_success": (
            coordinator.last_success.isoformat() if coordinator.last_success else None
        ),
        "last_address_check": (
            coordinator.last_address_check.isoformat()
            if coordinator.last_address_check
            else None
        ),
        "update_check_count": coordinator.update_check_count,
        "last_update_check": (
            coordinator.last_update_check.isoformat()
            if coordinator.last_update_check
            else None
        ),
        "last_update_result": coordinator.last_update_result,
        "last_update_error": coordinator.last_update_error,
        "last_schedule_revision": coordinator.last_schedule_revision,
        "last_schedule_revision_received": (
            coordinator.last_schedule_revision_received.isoformat()
            if coordinator.last_schedule_revision_received
            else None
        ),
        "address_auto_heals": coordinator.address_auto_heals,
    }


SENSORS: tuple[YasnoMonitorSensorDescription, ...] = (
    YasnoMonitorSensorDescription(
        key="electricity",
        translation_key="electricity",
        icon="mdi:transmission-tower",
        device_class=SensorDeviceClass.ENUM,
        options=[
            STATE_ELECTRICITY_NORMAL,
            STATE_ELECTRICITY_OUTAGE,
            STATE_ELECTRICITY_EMERGENCY,
            STATE_ELECTRICITY_NO_OUTAGES,
            STATE_ELECTRICITY_UNKNOWN,
        ],
        value_fn=lambda c, s: s.electricity_state if s else STATE_ELECTRICITY_UNKNOWN,
        attrs_fn=_electricity_attrs,
    ),
    YasnoMonitorSensorDescription(
        key="group",
        translation_key="group",
        icon="mdi:map-marker-check-outline",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c, s: tr(c.lang, "address_schedule_source"),
        attrs_fn=_group_attrs,
        uses_coordinator_directly=True,
    ),
    YasnoMonitorSensorDescription(
        key="next_planned_outage",
        translation_key="next_planned_outage",
        icon="mdi:calendar-remove",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c, s: s.next_planned_outage if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="next_connectivity",
        translation_key="next_connectivity",
        icon="mdi:calendar-check",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c, s: s.next_connectivity if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="next_probable_outage",
        translation_key="next_probable_outage",
        icon="mdi:calendar-question",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda c, s: s.next_probable_outage if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="minutes_to_outage",
        translation_key="minutes_to_outage",
        icon="mdi:timer-sand",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda c, s: s.minutes_to_outage if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="minutes_to_connectivity",
        translation_key="minutes_to_connectivity",
        icon="mdi:timer-check-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value_fn=lambda c, s: s.minutes_to_connectivity if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="status_today",
        translation_key="status_today",
        icon="mdi:calendar-today",
        device_class=SensorDeviceClass.ENUM,
        options=[
            STATE_STATUS_SCHEDULE_APPLIES,
            STATE_STATUS_NO_OUTAGES,
            STATE_STATUS_WAITING_FOR_SCHEDULE,
            STATE_STATUS_EMERGENCY_SHUTDOWNS,
            STATE_STATUS_UNKNOWN,
        ],
        value_fn=lambda c, s: s.status_today if s else STATE_STATUS_UNKNOWN,
    ),
    YasnoMonitorSensorDescription(
        key="status_tomorrow",
        translation_key="status_tomorrow",
        icon="mdi:calendar",
        device_class=SensorDeviceClass.ENUM,
        options=[
            STATE_STATUS_SCHEDULE_APPLIES,
            STATE_STATUS_NO_OUTAGES,
            STATE_STATUS_WAITING_FOR_SCHEDULE,
            STATE_STATUS_EMERGENCY_SHUTDOWNS,
            STATE_STATUS_UNKNOWN,
        ],
        value_fn=lambda c, s: s.status_tomorrow if s else STATE_STATUS_UNKNOWN,
    ),
    YasnoMonitorSensorDescription(
        key="schedule_today",
        translation_key="schedule_today",
        icon="mdi:clock-outline",
        value_fn=lambda c, s: s.schedule_today_text if s else tr(c.lang, "no_data"),
        attrs_fn=_schedule_today_attrs,
    ),
    YasnoMonitorSensorDescription(
        key="schedule_tomorrow",
        translation_key="schedule_tomorrow",
        icon="mdi:clock-time-four-outline",
        value_fn=lambda c, s: s.schedule_tomorrow_text if s else tr(c.lang, "no_data"),
        attrs_fn=_schedule_tomorrow_attrs,
    ),
    YasnoMonitorSensorDescription(
        key="total_outage_today",
        translation_key="total_outage_today",
        icon="mdi:clock-alert-outline",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        value_fn=lambda c, s: s.total_outage_today_hours if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="total_outage_tomorrow",
        translation_key="total_outage_tomorrow",
        icon="mdi:calendar-clock",
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTime.HOURS,
        value_fn=lambda c, s: s.total_outage_tomorrow_hours if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="schedule_updated_on",
        translation_key="schedule_updated_on",
        icon="mdi:update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c, s: s.schedule_updated_on if s else None,
    ),
    YasnoMonitorSensorDescription(
        key="connection",
        translation_key="connection",
        icon="mdi:lan-connect",
        device_class=SensorDeviceClass.ENUM,
        options=[
            STATE_CONNECTION_OK,
            STATE_CONNECTION_DEGRADED,
            STATE_CONNECTION_ERROR,
        ],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda c, s: c.connection_status,
        attrs_fn=_connection_attrs,
        uses_coordinator_directly=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Yasno Monitor sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        YasnoMonitorSensor(coordinator, description) for description in SENSORS
    )


class YasnoMonitorSensor(YasnoMonitorEntity, SensorEntity):
    """Sensor exposing Yasno schedule state, times or diagnostics."""

    entity_description: YasnoMonitorSensorDescription

    def __init__(
        self,
        coordinator: YasnoMonitorCoordinator,
        description: YasnoMonitorSensorDescription,
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        if self.entity_description.uses_coordinator_directly:
            return True
        return self.coordinator.data is not None

    @property
    def native_value(self) -> StateType | datetime:
        return self.entity_description.value_fn(
            self.coordinator, self.coordinator.data
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(
            self.coordinator, self.coordinator.data
        )
