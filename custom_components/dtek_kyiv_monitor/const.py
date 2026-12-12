"""Constants for DTEK Kyiv Monitor integration."""

from __future__ import annotations

from typing import Final
from zoneinfo import ZoneInfo

DOMAIN: Final = "dtek_kyiv_monitor"
NAME: Final = "DTEK Kyiv Monitor"

# Timezone
UA_TZ: Final = ZoneInfo("Europe/Kyiv")

# Modes
MODE_ADDRESS: Final = "address"
MODE_GROUP: Final = "group"

# Config entry data keys
CONF_MODE: Final = "mode"
CONF_REGION_ID: Final = "region_id"
CONF_REGION_NAME: Final = "region_name"
CONF_PROVIDER_ID: Final = "provider_id"
CONF_PROVIDER_NAME: Final = "provider_name"
CONF_HAS_CITIES: Final = "has_cities"
CONF_CITY_ID: Final = "city_id"
CONF_CITY_NAME: Final = "city_name"
CONF_STREET_ID: Final = "street_id"
CONF_STREET_NAME: Final = "street_name"
CONF_HOUSE_ID: Final = "house_id"
CONF_HOUSE_NAME: Final = "house_name"
CONF_GROUP: Final = "group"

# Options keys
CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_ADDRESS_CHECK_INTERVAL: Final = "address_check_interval"
CONF_PRESERVE_SCHEDULE_ON_EMERGENCY: Final = "preserve_schedule_on_emergency"
CONF_NOTIFY_GROUP_CHANGE: Final = "notify_group_change"

# Defaults & bounds
DEFAULT_SCAN_INTERVAL_MINUTES: Final = 5
MIN_SCAN_INTERVAL_MINUTES: Final = 1
MAX_SCAN_INTERVAL_MINUTES: Final = 60

DEFAULT_ADDRESS_CHECK_HOURS: Final = 1
MIN_ADDRESS_CHECK_HOURS: Final = 1
MAX_ADDRESS_CHECK_HOURS: Final = 24

PROBABLE_REFRESH_SECONDS: Final = 3600
REQUEST_TIMEOUT_SECONDS: Final = 20

# Events
EVENT_GROUP_CHANGED: Final = "dtek_kyiv_monitor_line_changed"

# Services
SERVICE_EXPORT_SCHEDULE_IMAGE: Final = "export_schedule_image"

# API Endpoints
BASE_API_URL: Final = "https://app.yasno.ua/api/blackout-service/public/shutdowns"
REGIONS_ENDPOINT: Final = f"{BASE_API_URL}/addresses/v2/regions"
CITIES_ENDPOINT: Final = f"{BASE_API_URL}/addresses/v2/cities"
STREETS_ENDPOINT: Final = f"{BASE_API_URL}/addresses/v2/streets"
HOUSES_ENDPOINT: Final = f"{BASE_API_URL}/addresses/v2/houses"
GROUP_BY_ADDRESS_ENDPOINT: Final = f"{BASE_API_URL}/addresses/v2/group"
PLANNED_OUTAGES_ENDPOINT: Final = (
    f"{BASE_API_URL}/regions/{{region_id}}/dsos/{{dso_id}}/planned-outages"
)
PROBABLE_OUTAGES_ENDPOINT: Final = f"{BASE_API_URL}/probable-outages"

# API Status values
API_STATUS_NO_OUTAGES: Final = "NoOutages"
API_STATUS_SCHEDULE_APPLIES: Final = "ScheduleApplies"
API_STATUS_WAITING_FOR_SCHEDULE: Final = "WaitingForSchedule"
API_STATUS_EMERGENCY_SHUTDOWNS: Final = "EmergencyShutdowns"

# API Event types
EVENT_DEFINITE: Final = "Definite"
EVENT_NOT_PLANNED: Final = "NotPlanned"
EVENT_POSSIBLE: Final = "Possible"

# Sensor states
STATE_ELECTRICITY_NORMAL: Final = "normal"
STATE_ELECTRICITY_OUTAGE: Final = "outage"
STATE_ELECTRICITY_EMERGENCY: Final = "emergency"
STATE_ELECTRICITY_NO_OUTAGES: Final = "no_outages"
STATE_ELECTRICITY_UNKNOWN: Final = "unknown"

STATE_STATUS_SCHEDULE_APPLIES: Final = "schedule_applies"
STATE_STATUS_NO_OUTAGES: Final = "no_outages"
STATE_STATUS_WAITING_FOR_SCHEDULE: Final = "waiting_for_schedule"
STATE_STATUS_EMERGENCY_SHUTDOWNS: Final = "emergency_shutdowns"
STATE_STATUS_UNKNOWN: Final = "unknown"

STATE_CONNECTION_OK: Final = "ok"
STATE_CONNECTION_DEGRADED: Final = "degraded"
STATE_CONNECTION_ERROR: Final = "error"

API_TO_DAY_STATUS: Final[dict[str, str]] = {
    API_STATUS_SCHEDULE_APPLIES: STATE_STATUS_SCHEDULE_APPLIES,
    API_STATUS_NO_OUTAGES: STATE_STATUS_NO_OUTAGES,
    API_STATUS_WAITING_FOR_SCHEDULE: STATE_STATUS_WAITING_FOR_SCHEDULE,
    API_STATUS_EMERGENCY_SHUTDOWNS: STATE_STATUS_EMERGENCY_SHUTDOWNS,
}
