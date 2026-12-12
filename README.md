# DTEK Kyiv Monitor for Home Assistant

Address-based electricity outage schedules for buildings served by **DTEK Kyiv City Networks** (ДТЕК Київські електромережі).

This is a standalone test integration copied from the Yasno Monitor codebase and adapted to the DTEK Kyiv address-based schedule. It uses a separate Home Assistant domain, `dtek_kyiv_monitor`, so it can be installed and tested **alongside the original Yasno Monitor**. It does not modify the original integration or its entities.

## Data source

The integration requests schedule data from the DTEK Kyiv website's internal Yii2 AJAX interface (`POST /ua/ajax`) using the `dtek-blackout-client` Python package. DTEK does not publish this interface as a documented public REST API; it is the same JSON interface used by the website.

- The building is resolved by its street and house number in DTEK's address directory.
- `fact` is used for the confirmed schedule for today and tomorrow.
- `preset` is exposed as the weekly preliminary schedule.
- A building can be assigned more than one DTEK supply line. The integration compares all assigned lines. It publishes a confirmed schedule only when every line has a complete, identical slot map. If line schedules differ or one is missing, the affected date is reported as unavailable/ambiguous instead of silently selecting the first line.
- A daily schedule is accepted only when all 48 half-hour slots are present.

The integration currently supports **Kyiv city / DTEK Kyiv City Networks (KEM)** only. It is not intended for Kyiv oblast or other DTEK regions.

## Installation

After the change is merged into the repository's default branch, add this repository to HACS as a custom integration:

1. HACS → Integrations → menu → Custom repositories.
2. Add `Kuresha-HA/Test` and choose the **Integration** category.
3. Install **DTEK Kyiv Monitor** and restart Home Assistant.
4. Add the integration from Settings → Devices & services → Add integration.

The integration dependency `dtek-blackout-client==0.2.1` is installed automatically by Home Assistant from the manifest.

## Configuration

The setup uses Home Assistant's searchable combo-box selector, following the approach used by the DTEK Monitor integration. The first field is populated with the complete Kyiv street directory returned by DTEK. Start typing any fragment of the street name; the combo box filters the available options as you type, including matches from the middle of a word. Select the exact official street. The next field is populated with all house numbers returned for that street. Type any fragment of the number to filter the list (for example, `1` can show `1`, `11`, `16`, `1/2` and `9/16` when present), then select the exact DTEK value. This preserves suffixes and separators and does not ask you to retype the official spelling.

For buildings with several supply lines, the integration does not assume that the first line is correct. When the lines have different schedules, confirmed schedule sensors for the affected date remain unknown and the reason is shown in diagnostics.

## Entities

The integration retains the schedule, status, countdown, calendar, image, connection and refresh entities from the original project, but they belong to the separate `dtek_kyiv_monitor` domain and have independent entity/device registry identifiers.

Available information includes:

- confirmed schedule for today and tomorrow;
- weekly preliminary schedule;
- current electricity state and next outage / restoration;
- outage durations and 48 half-hour slot arrays;
- rendered schedule images;
- planned and preliminary calendar events;
- connection diagnostics, assigned DTEK line IDs and multi-line ambiguity details.

The legacy `group` sensor reports DTEK supply-line identifiers, not the former Yasno queue number.

## Safety and limitations

- This integration is experimental and should be tested before using its entities in critical automations.
- DTEK's website interface may change without notice. If that happens, the dependency or this integration may need an update.
- The DTEK website's `first` and `second` slot markers are represented in the existing 30-minute schedule model as definite outage markers.
- Do not infer an individual apartment's supply line from the building-level response if DTEK lists multiple lines. The integration deliberately marks differing line schedules as ambiguous.

## Development

The CI workflow runs Home Assistant's `hassfest`, HACS validation, and unit tests for address-flow translation keys, searchable selector configuration, the DTEK client contract, and schedule conversion. A successful validation of a commit whose message starts with `Release DTEK` automatically publishes a GitHub release using the version in `manifest.json`; HACS then displays a semantic version instead of a commit hash.



### DTEK schedule slot format

DTEK returns 24 hourly cells (keys 1–24), not 48 half-hour cells. The values `first`/`second` and `mfirst`/`msecond` represent the first/second half-hour within an hourly cell; the converter preserves those 30-minute boundaries.


### Address mode and internal DTEK feeder IDs

In address mode, the configured street and house determine the schedule. DTEK's address response also assigns an internal feeder identifier (for example, `GPV1.1`) which the API uses to retrieve the schedule data. This identifier is retained only as a diagnostic attribute; the user-facing schedule source is shown as `By address` and the diagnostic entity is categorized as diagnostic.
