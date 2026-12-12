"""The DTEK Kyiv Monitor integration."""

from __future__ import annotations

from contextlib import suppress
import os
from pathlib import Path
import tempfile

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, SERVICE_EXPORT_SCHEDULE_IMAGE
from .coordinator import YasnoMonitorCoordinator

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.IMAGE,
    Platform.SENSOR,
]

type YasnoMonitorConfigEntry = ConfigEntry[YasnoMonitorCoordinator]

_EXPORT_SCHEMA = vol.Schema(
    {
        vol.Optional("day", default="today"): vol.In(["today", "tomorrow"]),
        vol.Optional("path"): cv.string,
        vol.Optional("entry_id"): cv.string,
    }
)


def _is_allowed_export_path(hass: HomeAssistant, raw_path: str) -> str:
    """Validate and normalize target PNG output path inside /media or /config/www."""
    abs_path = os.path.abspath(raw_path)
    real_path = os.path.realpath(abs_path)
    allowed_roots = (
        Path(os.path.realpath("/media")),
        Path(os.path.realpath("/config/www")),
        Path("/media"),
        Path("/config/www"),
    )
    p_abs = Path(abs_path)
    p_real = Path(real_path)
    in_allowed_root = any(
        p_abs.is_relative_to(root) or p_real.is_relative_to(root)
        for root in allowed_roots
    )
    if not (in_allowed_root or hass.config.is_allowed_path(abs_path)):
        raise HomeAssistantError(
            f"Export path must reside inside /media or /config/www (got: {raw_path})"
        )
    return abs_path


def _write_atomic(target_path: str, payload: bytes) -> None:
    """Atomically write PNG payload to disk."""
    dst = Path(target_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".dtek_", suffix=".tmp", dir=str(dst.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.replace(tmp_name, dst)
    except Exception:
        with suppress(OSError):
            os.unlink(tmp_name)
        raise


def _register_services(hass: HomeAssistant) -> None:
    """Register DTEK Kyiv Monitor domain services once."""
    if hass.services.has_service(DOMAIN, SERVICE_EXPORT_SCHEDULE_IMAGE):
        return

    async def _async_handle_export_schedule_image(
        call: ServiceCall,
    ) -> ServiceResponse:
        from .image import async_render_schedule_image_bytes

        day = str(call.data.get("day", "today"))
        entry_id = call.data.get("entry_id")

        target_entry: ConfigEntry | None = None
        if entry_id:
            candidate = hass.config_entries.async_get_entry(str(entry_id))
            if (
                candidate is not None
                and candidate.domain == DOMAIN
                and candidate.state == ConfigEntryState.LOADED
            ):
                target_entry = candidate
        else:
            for candidate in hass.config_entries.async_entries(DOMAIN):
                if (
                    candidate.state == ConfigEntryState.LOADED
                    and getattr(candidate, "runtime_data", None) is not None
                ):
                    target_entry = candidate
                    break

        if target_entry is None or getattr(target_entry, "runtime_data", None) is None:
            raise HomeAssistantError("No loaded DTEK Kyiv Monitor config entry found")

        raw_path = str(
            call.data.get("path") or f"/media/dtek_schedule_{day}.png"
        ).strip()
        abs_path = _is_allowed_export_path(hass, raw_path)

        coordinator: YasnoMonitorCoordinator = target_entry.runtime_data
        png_bytes, meta = await async_render_schedule_image_bytes(hass, coordinator, day)
        await hass.async_add_executor_job(_write_atomic, abs_path, png_bytes)

        return {
            "path": abs_path,
            "bytes": len(png_bytes),
            "day": meta["day"],
            "date": meta["date"],
            "group": meta["group"],
            "status": meta["status"],
            "is_emergency": meta["is_emergency"],
            "slots_text": meta["slots_text"],
            "total_outage_hours": meta["total_outage_hours"],
            "updated_text": meta["updated_text"],
            "schedule_signature": meta["schedule_signature"],
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_EXPORT_SCHEDULE_IMAGE,
        _async_handle_export_schedule_image,
        schema=_EXPORT_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
) -> bool:
    """Set up DTEK Kyiv Monitor from a config entry."""
    coordinator = YasnoMonitorCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except Exception:
        await coordinator.async_close()
        raise

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _register_services(hass)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
) -> None:
    """Reload integration when options or location change (skip background self-heal)."""
    coordinator = getattr(entry, "runtime_data", None)
    if coordinator is not None and coordinator.consume_reload_suppression():
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant,
    entry: YasnoMonitorConfigEntry,
) -> bool:
    """Unload a DTEK Kyiv Monitor config entry."""
    entry.runtime_data.async_cancel_tick()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_close()
        remaining = [
            e
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != entry.entry_id and e.state == ConfigEntryState.LOADED
        ]
        if not remaining and hass.services.has_service(
            DOMAIN, SERVICE_EXPORT_SCHEDULE_IMAGE
        ):
            hass.services.async_remove(DOMAIN, SERVICE_EXPORT_SCHEDULE_IMAGE)
    return unloaded
