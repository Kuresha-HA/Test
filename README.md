# DTEK Kyiv Monitor for Home Assistant

Address-based electricity outage schedules for buildings served by **DTEK Kyiv City Networks** (ДТЕК Київські електромережі).

The integration uses a separate Home Assistant domain, `dtek_kyiv_monitor`, and resolves every schedule from the selected street and exact house number. It does not ask the user to select a power queue.

## Data source and refresh flow

The integration follows the data flow used by the DTEK Kyiv website itself:

1. Open `https://www.dtek-kem.com.ua/ua/shutdowns` in a persistent browser-compatible `curl_cffi` session and retain the session cookies and CSRF token.
2. Parse the website's embedded `DisconSchedule.fact` and `DisconSchedule.preset` objects from the page HTML.
3. Request the selected building through `POST /ua/ajax` using `method=getHomeNum` and the exact `city`, `street`, and `house_num` fields. The address response supplies the house's assigned feeder IDs and the publication flags.
4. Use the source revision in `fact.update` (or `preset.updateFact`) with `method=checkDisconUpdate`. When DTEK reports a change, replace the returned schedule blocks and apply any updated publication flags.
5. Build the schedule only when the website confirms publication. The integration fails closed when the source timestamp or required schedule data is missing.

The transport uses `curl_cffi` with a Chrome-compatible TLS/HTTP fingerprint, persistent cookies, CSRF refresh, and bounded retries for WAF responses. This cannot bypass a hard block imposed by DTEK.

## Schedule interpretation

DTEK returns 24 hourly cells (keys 1–24). Each cell can describe the whole hour or one of its two half-hours:

| DTEK value | Meaning |
| --- | --- |
| `yes` | Power available for the whole hour |
| `no` | Definite outage for the whole hour |
| `maybe` | Possible outage for the whole hour |
| `first` / `second` | Definite outage in the first / second 30 minutes |
| `mfirst` / `msecond` | Possible outage in the first / second 30 minutes |

For addresses with more than one assigned feeder ID, complete slot maps are combined at 30-minute resolution. A definite outage on any assigned feeder takes precedence over a possible outage; a possible outage takes precedence over power-on. Adjacent intervals of the same type are merged for the text schedule.

The confirmed daily schedule comes from `fact`. The weekly `preset` is used only when DTEK publishes it through `showTablePlan`, and it is presented as a preliminary / possible schedule rather than a confirmed daily outage.

The integration currently supports **Kyiv city / DTEK Kyiv City Networks (KEM)** only. It is not intended for Kyiv oblast or other DTEK regions.

## Installation

Add this repository to HACS as a custom integration:

1. HACS → Integrations → menu → Custom repositories.
2. Add `Kuresha-HA/Test` and choose the **Integration** category.
3. Install **DTEK Kyiv Monitor** and restart Home Assistant.
4. Add the integration from Settings → Devices & services → Add integration.

The manifest installs `curl_cffi==0.16.3` and `dtek-blackout-client==0.2.1` automatically.

## Configuration

The setup uses Home Assistant's searchable combo-box selector. The first field is populated with the complete Kyiv street directory returned by DTEK. Type any fragment of the street name, including a fragment from the middle, and select the exact official street. The next field is populated with the house numbers for that street. Type any fragment of a house number (for example, `1` can match `1`, `11`, `16`, `1/2`, and `9/16` when present) and select the exact DTEK entry.

## Entities

The integration exposes:

- confirmed schedule for today and tomorrow;
- preliminary weekly schedule when DTEK publishes it;
- current scheduled electricity state and next outage / restoration;
- outage durations and 48 half-hour state values;
- rendered schedule images;
- planned and preliminary calendar events;
- connection diagnostics, address details, assigned feeder IDs, publication flags, and schedule ambiguity details.

Feeder IDs such as `GPV1.1` are internal DTEK identifiers retained for diagnostics and schedule lookup. The user-facing schedule source remains **By address**.

## Safety and limitations

- This integration is experimental. Verify its output against the DTEK page before using its entities in critical automations.
- DTEK's website interface is not a documented public REST API and may change without notice.
- A WAF / anti-bot hard block cannot be resolved by changing schedule parsing. In that case the integration reports a connection error instead of inventing schedule data.
- If DTEK does not publish a current schedule or its source timestamp cannot be verified, the integration marks the schedule unavailable rather than treating missing data as power-on.

## Development and validation

GitHub Actions runs Home Assistant `hassfest`, HACS validation, and tests for:

- CSRF and embedded `DisconSchedule` HTML parsing;
- exact-house `getHomeNum` requests and `checkDisconUpdate` deltas;
- publication flags and source timestamp validation;
- all 24 hourly codes and 48 half-hour states;
- multiple feeder IDs and continuous outage intervals;
- a golden schedule transcribed from the DTEK Kyiv address-page screenshot supplied during development.

A successful validation of a commit whose message starts with `Release DTEK` automatically publishes a GitHub Release using the version in `manifest.json`.
