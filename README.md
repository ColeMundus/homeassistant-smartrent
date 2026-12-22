<img align="right" src="custom_components/smartrent/brand/icon.png" alt="SmartRent" width="72" height="72">

# SmartRent for Home Assistant

[![Validate](https://github.com/ColeMundus/homeassistant-smartrent/actions/workflows/validate.yml/badge.svg?branch=main)](https://github.com/ColeMundus/homeassistant-smartrent/actions/workflows/validate.yml)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE.md)

Bring your SmartRent thermostat, locks, lights and sensors into Home Assistant. Use the standard Home Assistant controls in dashboards and automations, and receive device updates over SmartRent’s cloud connection.

[Installation](#installation) · [Thermostat examples](#thermostat-examples) · [Troubleshooting](#troubleshooting) · [Report an issue](https://github.com/ColeMundus/homeassistant-smartrent/issues/new)

## Supported devices

| Device | Controls and readings |
| --- | --- |
| Thermostats | Heat, cool, heat/cool, off, setpoints, fan mode, room temperature and humidity |
| Door locks | Lock and unlock, reported position, battery and notifications |
| Leak and motion sensors | Water or motion detection and battery level |
| Switches and dimmers | On, off and brightness for supported dimmers |

Available entities depend on the devices and permissions assigned to your SmartRent resident account. This integration requires internet access.

## Installation

Choose the source that matches the features you need. Each download includes the complete repository.

| Source | Included features |
| --- | --- |
| [Main branch](https://github.com/ColeMundus/homeassistant-smartrent/archive/refs/heads/main.zip) | SmartRent devices and cloud updates |
| [Reliability branch](https://github.com/ColeMundus/homeassistant-smartrent/archive/refs/heads/fix/smartrent-state-recovery.zip) · [PR #1](https://github.com/ColeMundus/homeassistant-smartrent/pull/1) | Combined mode and temperature changes, session recovery and expanded device discovery |
| [Guest access branch](https://github.com/ColeMundus/homeassistant-smartrent/archive/refs/heads/feat/guest-access.zip) · [PR #2](https://github.com/ColeMundus/homeassistant-smartrent/pull/2) | All reliability changes plus [guest PIN actions and an optional dashboard card](https://github.com/ColeMundus/homeassistant-smartrent/blob/feat/guest-access/GUEST_ACCESS.md) |

1. Back up Home Assistant before upgrading. Every SmartRent fork uses the same `smartrent` domain. Keep a single copy installed and disable automatic updates from any previous source.
2. Copy the extracted `custom_components/smartrent` directory into your Home Assistant configuration directory. Replace the existing directory if present. The manifest should be at `config/custom_components/smartrent/manifest.json`.
3. Restart Home Assistant. If SmartRent is already configured, keep the existing entry.
4. For a new account, open **Settings → Devices & services → Add integration**, search for **SmartRent** and enter your resident email and password. Supply a fresh two-factor code if requested.

## Thermostat examples

Replace `climate.hall` with your entity ID. These examples use a Home Assistant instance configured for Fahrenheit. Use the corresponding values in your configured display unit.

### Cool to 75°F

```yaml
action: climate.set_temperature
target:
  entity_id: climate.hall
data:
  hvac_mode: cool
  temperature: 75
```

### Keep the room between 68°F and 75°F

```yaml
action: climate.set_temperature
target:
  entity_id: climate.hall
data:
  hvac_mode: heat_cool
  target_temp_low: 68
  target_temp_high: 75
```

On the main branch, select the mode first if Home Assistant rejects a combined change. The reliability branch handles both target formats in a single action.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| A thermostat changes back | Check the physical thermostat and the hub’s connection. A cloud acknowledgement can arrive before the device reports its state. |
| A lock times out | Check the door before sending another command. A timeout leaves the physical outcome uncertain. |
| Devices stay unavailable | Check the SmartRent app, then reload the integration from **Settings → Devices & services**. |
| Home Assistant requests authentication | Follow the reauthentication prompt and use a new two-factor code if needed. |

When [reporting a problem](https://github.com/ColeMundus/homeassistant-smartrent/issues/new), include both version numbers, the device type, the action you tried and the result. Remove addresses, account details, identifiers, PINs and tokens from any excerpts. Keep the rotating `smartrent_diagnostic.log` file private.

## Credits and license

This independent community integration builds on [Zachery Thomas’s original project](https://github.com/ZacheryThomas/homeassistant-smartrent), [Vincent’s reliability work](https://github.com/vincent861223/homeassistant-smartrent) and [smartrent-py](https://github.com/ZacheryThomas/smartrent-py). The guest access work builds on [Alex Schittko’s contribution](https://github.com/ZacheryThomas/homeassistant-smartrent/pull/54).

Integration code is available under the [MIT license](LICENSE.md). The SmartRent icon and logo come from [Home Assistant Brands](https://github.com/home-assistant/brands/tree/e154ec99916596f7c4507ced5f47d5ca6199e43f/custom_integrations/smartrent) and belong to their respective owners.
