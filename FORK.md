# Fork notes

This branch starts at [Vincent’s v0.5.10](https://github.com/vincent861223/homeassistant-smartrent/tree/e53d9d41c875f5a5ff266e62f2026bd560950eb9). His [original notes](https://github.com/vincent861223/homeassistant-smartrent/blob/e53d9d41c875f5a5ff266e62f2026bd560950eb9/FORK.md) document command delivery, timing and field observations. The integration still depends on the published `smartrent-py==0.5.2`. Review all runtime overrides in `patches.py` before upgrading that dependency.

## Behavior

| Area | Decision |
| --- | --- |
| Commands | Keep Vincent’s fresh command connection and mandatory channel join acknowledgement. A command reply can be absent. Only a subsequent push counts as a device report. |
| Climate | Advertise single and range targets so HA can validate a combined mode and target change. Use the requested mode while its echo is pending. A newer command, device report or unload cancels the pending resend. |
| Lock | Send once and wait up to 16 seconds for a bolt report. An ambiguous timeout never triggers another automatic unlock. Missing notification metadata preserves the last known value. |
| Recovery | Rejoin first, then catch up with a bounded REST read. Keep the last complete thermostat reading when attributes are missing. Explicit online and offline reports still apply. Discard reads superseded by newer requests or pushes. |
| Sessions | Exchange one-time codes in the config flow. Save rotated tokens immediately. Reauthentication reloads explicitly, so normal rotations leave the integration running. |
| Discovery | Merge hub and unit records by device ID. Keep hub results if optional unit discovery fails. |
| Migration | Convert numeric entity unique IDs in place before platform setup. Preserve user entity names, device identifiers and sensor IDs. Log conflicts and leave both registry rows untouched. Back up before upgrading or downgrading. |

## Sources and tradeoffs

- [Krab1](https://github.com/Krab1/homeassistant-smartrent/tree/aab4a0a), [abipalli](https://github.com/ZacheryThomas/homeassistant-smartrent/pull/50) and [reilandeubank](https://github.com/ZacheryThomas/homeassistant-smartrent/pull/51) informed the config flow and restart behavior. [cjchaffin](https://github.com/cjchaffin/smartrent-py/tree/fix/shared-token-refresh) covered concurrent token requests.
- [Andrey Raketskiy’s migration](https://github.com/ZacheryThomas/homeassistant-smartrent/pull/53) is adapted here with a collision check. [ggitaceblade](https://github.com/ggitaceblade/smartrent-py) identified missing lock and thermostat fields.
- [JMacIV](https://github.com/ZacheryThomas/smartrent-py/pull/16), [aounakram](https://github.com/ZacheryThomas/smartrent-py/pull/17) and [cjchaffin](https://github.com/ZacheryThomas/smartrent-py/pull/18) contributed the late subscription, unit discovery and bounded queue approaches.
- [Tobias Wooldridge’s field notes](https://github.com/TobiasWooldridge/smartrent-py/blob/thw-fixes/CHANGELOG.md) describe dropped commands over a reused socket. His lock notification codes need validation across hardware models. [Alex’s transport notes](https://github.com/alex4108/smartrent-py/blob/ac91fef/docs/command_transport.md) explain why a missing acknowledgement is ambiguous.
- [Abas-Tim’s fractional temperature work](https://github.com/Abas-Tim/homeassistant-smartrent) assumes a Celsius API. Switching all accounts to that interpretation could send incorrect targets to Fahrenheit devices. Wait for reliable unit metadata or an explicit per-device setting.

## Review checklist

1. Run the offline suite and pre-commit checks from the README.
2. On a supervised test account, check sign-in, reload, restart and one token rotation. Confirm previous entity names and automations survive.
3. Verify an off-to-cool change, both auto limits and a manual thermostat change during a pending command. Compare physical readings with HA after reconnect.
4. Test locks only with someone at the door and a physical key available. A reported value alone cannot prove physical movement.
