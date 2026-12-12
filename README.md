# Yasno Monitor for Home Assistant

![Yasno Monitor](https://raw.githubusercontent.com/Kuresha-HA/Yasno_Monitor/main/assets/social_preview.png)

<p align="center">
  <strong>🇬🇧 English</strong> &nbsp;|&nbsp; <a href="README.uk.md">🇺🇦 Українська</a>
</p>

<p align="center">
  <a href="https://github.com/hacs/integration"><img src="https://img.shields.io/badge/HACS-Custom-41BDF5.svg" alt="HACS Custom"></a>
  <a href="https://github.com/Kuresha-HA/Yasno_Monitor/releases"><img src="https://img.shields.io/github/v/release/Kuresha-HA/Yasno_Monitor" alt="Latest Release"></a>
  <a href="https://github.com/Kuresha-HA/Yasno_Monitor/actions/workflows/validate.yml"><img src="https://github.com/Kuresha-HA/Yasno_Monitor/actions/workflows/validate.yml/badge.svg" alt="Validate Integration"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License: MIT"></a>
</p>

**Yasno Monitor** is a fast, resilient Home Assistant integration for tracking **Yasno** power outage schedules across Ukraine (Kyiv, Dnipro & regional DSOs) via the official public JSON API (`app.yasno.ua`) — **zero HTML scraping, zero CAPTCHAs, and zero bot-protection blocks**.

---

## Why Yasno Monitor?

| Problem in Other Integrations | How Yasno Monitor Solves It |
|---|---|
| `ha-yasno-outages` breaks and triggers manual Repairs whenever Yasno renumbers internal `streetId` / `houseId` values | **Self-Healing Address Lookup:** stores your text address (`city / street / house`). On any HTTP `404` or scheduled re-check, it re-resolves fresh IDs and your queue automatically |
| Reassigning a building to a new queue (e.g. `45.1 → 46.1`) spawns duplicate `..._2` entities and breaks automations | **Group-Free `unique_id`:** every entity uses `entry_id_key`. Queue changes update in-place with identical `entity_id`s, firing `yasno_monitor_group_changed` + a notification |
| Website scrapers drop into `unavailable` every ~20 min behind anti-bot WAFs | **Anti-Flicker JSON Cache:** transient network errors never wipe sensors — the last valid schedule stays active while diagnostic `connection` reports `degraded`/`error` |
| Slow 15-minute polling & stale slots after `XX:00` | **5-minute polling** (configurable `1–60` min) + **local `:00` wall-clock ticker** flips timers and slot states right on the minute boundary |
| Missing helper metrics for dashboards & Telegram bots | Built-in `minutes_to_outage`, `minutes_to_connectivity`, `schedule_today` / `tomorrow`, `total_outage_today` / `tomorrow`, `group`, and `half_hours_48` arrays |

---

## Installation (HACS)

> [!NOTE]
> Installation steps & documentation are rendered right inside HACS (`render_readme: true`).

### One-Click Install

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Kuresha-HA&repository=Yasno_Monitor&category=integration)

### Manual Installation

1. Open **HACS → Integrations → ⋮ (top right menu) → Custom repositories**.
2. Paste the repository URL:
   ```text
   https://github.com/Kuresha-HA/Yasno_Monitor
   ```
3. Select category **Integration** and click **Add**.
4. Search for **Yasno Monitor**, click **Download**, and **restart Home Assistant**.
5. Go to **Settings → Devices & Services → Add Integration → Yasno Monitor**.

---

## Configuration & Options

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=yasno_monitor)

- **Address Mode (Recommended):**
  Select **Region → Provider (DSO) → Settlement (when required, e.g. Dnipro region) → Search & pick Street → Search & pick House**.
  Your text address is saved alongside cached IDs so Yasno Monitor self-heals on ID renumbering and automatically tracks queue changes.
- **Queue Mode:**
  Quick setup directly by queue number (e.g., `46.1`).
- **Options (`Configure`):**
  - **Schedule polling interval (`scan_interval`):** `1–60` min (default `5` min).
  - **Address & queue verification interval (`address_check_interval`):** `1–24` hours (default `1` hour).
  - **Preserve last schedule during emergency shutdowns (`preserve_schedule_on_emergency`):** keep showing the last planned slots as a reference while `emergency_outages` is `on` (default `true`).
  - **Notify on queue change (`notify_group_change`):** create a Home Assistant Persistent Notification whenever your building moves to a new queue (default `true`).
- **Reconfigure Flow:** switch between Address and Queue mode or change your address anytime without losing `entity_id`s or history.

---

## Entities (`21` per entry)

### Sensors (`sensor.*`)

| Entity Key | Description | Example / Notes |
|---|---|---|
| `electricity` | Current scheduled electricity state | `normal`, `outage`, `emergency`, `no_outages`, `unknown` |
| `group` | Active outage queue | `46.1` (attrs: `address`, `street_id`, `house_id`, `previous_group`, `address_auto_heals`) |
| `next_planned_outage` | Next scheduled outage timestamp | ISO timestamp or `unknown` |
| `next_connectivity` | Expected grid restoration timestamp (merges across `00:00`) | ISO timestamp or `unknown` |
| `next_probable_outage` | Next weekly probable outage ("grey zone") | ISO timestamp or `unknown` |
| `minutes_to_outage` | Minutes until the next planned outage (`min`) | `15` (updates locally every minute) |
| `minutes_to_connectivity` | Minutes until expected restoration (`min`) | `150` (updates locally every minute) |
| `status_today` | Schedule regime for today | `schedule_applies`, `no_outages`, `waiting_for_schedule`, `emergency_shutdowns`, `unknown` |
| `status_tomorrow` | Schedule regime for tomorrow | `waiting_for_schedule`, `schedule_applies`, ... |
| `schedule_today` | Readable slot ranges for today | `00:00–04:00, 09:00–15:00, 19:00–00:00` (attrs: `slots`, `slots_count`, `total_outage_hours`, `half_hours_48`) |
| `schedule_tomorrow` | Readable slot ranges for tomorrow | `Очікуємо графік` or slot list |
| `total_outage_today` | Total outage duration today (`h`) | `15.0` |
| `total_outage_tomorrow` | Total outage duration tomorrow (`h`) | `0.0` |
| `schedule_updated_on` | Server `updatedOn` timestamp (`diagnostic`) | ISO timestamp |
| `connection` | Yasno API health (`diagnostic`) | `ok`, `degraded`, `error` (`consecutive_failures`, `last_error`, `last_success`, `address_auto_heals`) |

### Binary Sensors, Calendars & Buttons

| Platform | Entity Key | Description |
|---|---|---|
| `binary_sensor` | `power_scheduled` | `on` when power is expected, `off` during scheduled outage, `unknown` if no slots exist (e.g., emergency shutdowns without schedule) |
| `binary_sensor` | `emergency_outages` | `on` when regional `EmergencyShutdowns` are active |
| `calendar` | `planned_outages` | Planned outages calendar (adjacent cross-midnight slots merged) |
| `calendar` | `probable_outages` | Weekly probable outage calendar |
| `button` | `refresh_schedule` | Force immediate schedule refresh |
| `button` | `recheck_address` | Force immediate text address lookup & queue check (Address mode only) |

---

## Automation Examples

### 1. Notify When Your Building Changes Queue (`yasno_monitor_group_changed`)

```yaml
automation:
  - alias: "Yasno: Building queue changed"
    trigger:
      - trigger: event
        event_type: yasno_monitor_group_changed
    action:
      - action: notify.telegram
        data:
          message: >-
            🔄 Yasno queue updated for {{ trigger.event.data.address }}:
            {{ trigger.event.data.old_group }} ➡️ {{ trigger.event.data.new_group }}
```

### 2. Alert 15 Minutes Before Scheduled Outage

```yaml
automation:
  - alias: "Yasno: 15-minute outage warning"
    trigger:
      - trigger: numeric_state
        entity_id: sensor.my_home_minutes_to_outage
        below: 16
    condition:
      - condition: state
        entity_id: binary_sensor.my_home_emergency_outages
        state: "off"
    action:
      - action: notify.telegram
        data:
          message: >-
            ⚠️ Planned outage in {{ states('sensor.my_home_minutes_to_outage') }} min
            (expected back at {{ as_timestamp(states('sensor.my_home_next_connectivity')) | timestamp_custom('%H:%M') }}).
```

---

## Troubleshooting & Diagnostics

- **Download Diagnostics:** **Settings → Devices & Services → Yasno Monitor → ⋮ → Download diagnostics** exports full sanitized health counters (`consecutive_failures`, `last_error`, `address_auto_heals`, `previous_group`, and live snapshot).
- **House number matching:** In Address mode, house lookups require an exact match (so `"16"` never collides with `"16А"`).
- **Bugs & Feature Requests:** [GitHub Issues](https://github.com/Kuresha-HA/Yasno_Monitor/issues).
