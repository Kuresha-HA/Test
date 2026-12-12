"""Diagnostics support for DTEK Kyiv Monitor."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import YasnoMonitorConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
) -> dict[str, Any]:
    """Return diagnostics for a DTEK Kyiv Monitor config entry."""
    coordinator = entry.runtime_data
    snap = coordinator.data
    return {
        "entry": {
            "title": entry.title,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        "health": {
            "source": coordinator.source_name,
            "dtek_line_ids": list(coordinator.house_group_ids),
            "schedule_ambiguities": dict(coordinator.schedule_ambiguities),
            "connection_status": coordinator.connection_status,
            "consecutive_failures": coordinator.consecutive_failures,
            "last_error": coordinator.last_error,
            "last_success": (
                coordinator.last_success.isoformat()
                if coordinator.last_success
                else None
            ),
            "last_address_check": (
                coordinator.last_address_check.isoformat()
                if coordinator.last_address_check
                else None
            ),
            "address_auto_heals": coordinator.address_auto_heals,
            "previous_group": coordinator.previous_group,
        },
        "snapshot": {
            "schedule_source": coordinator.source_name,
            "group": snap.group if snap else None,
            "electricity_state": snap.electricity_state if snap else None,
            "status_today": snap.status_today if snap else None,
            "status_tomorrow": snap.status_tomorrow if snap else None,
            "schedule_today": snap.schedule_today_text if snap else None,
            "schedule_tomorrow": snap.schedule_tomorrow_text if snap else None,
            "next_planned_outage": (
                snap.next_planned_outage.isoformat()
                if snap and snap.next_planned_outage
                else None
            ),
            "next_connectivity": (
                snap.next_connectivity.isoformat()
                if snap and snap.next_connectivity
                else None
            ),
        },
    }
