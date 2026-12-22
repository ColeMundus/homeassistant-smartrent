# SmartRent for Home Assistant

Control SmartRent thermostats, locks, lights and switches in Home Assistant. Monitor leak and motion sensors, battery levels and device availability.

This community fork builds on [Zachery Thomas’s integration](https://github.com/ZacheryThomas/homeassistant-smartrent) and [Vincent’s reliability fixes](https://github.com/vincent861223/homeassistant-smartrent). The [fork notes](FORK.md) explain the design, changes and contributors.

> [!IMPORTANT]
> This branch is a review build. It has been tested offline against Home Assistant 2026.11.1 and `smartrent-py` 0.5.2. Live SmartRent behavior still needs verification.

## Try a review build

1. Back up Home Assistant, including its entity registry. All forks share the `smartrent` domain, so install only one at a time.
2. Copy the branch’s `custom_components/smartrent` directory into `config/custom_components/`. Replace the old directory completely if upgrading.
3. Restart Home Assistant. For a new installation, open **Settings → Devices & services → Add integration → SmartRent**.
4. Sign in with your resident account. Supply a fresh two-factor code if requested. Home Assistant stores account credentials and the rotating refresh token in the config entry. Protect your backups.

The default HACS listing installs the original integration. A HACS release of this fork needs a published `smartrent.zip`. Do not install an upstream update over a review build.

## Using the thermostat

Use one target for Heat or Cool and both limits for Heat/Cool. To switch from Off to Cool in one action, include the mode.

```yaml
action: climate.set_temperature
target:
  entity_id: climate.hall
data:
  hvac_mode: cool
  temperature: 75
```

The example assumes Home Assistant displays Fahrenheit. The thermostat reports whole degrees Fahrenheit. Home Assistant converts display units. The entity waits for reported state, so a successful service call can precede a visible change.

## Guest access

Administrators can [manage guest PINs](GUEST_ACCESS.md) through four actions and an optional dashboard card. Test with a supervised account before relying on it for access.

## Troubleshooting

- If an account needs a new code, use the reauthentication prompt. Reload the integration after a network outage if devices stay unavailable.
- If a lock command times out, check the door before sending another command. A missing report leaves the outcome uncertain.
- Review `smartrent_diagnostic.log` locally. Redact personal data, device identifiers and access details before sharing any excerpts.

## Development

Run the offline suite with Python 3.14 in a virtual environment.

```sh
python -m pip install -r requirements_test.txt
python -m pytest -q
```

Run `pre-commit run --all-files` with Python 3.11 for the repository’s pinned formatting and type checks. Tests use simulated API responses and require no SmartRent account.
