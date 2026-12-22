# Guest access

This optional dashboard card and four actions adapt [Alex Schittko’s guest access work](https://github.com/ZacheryThomas/homeassistant-smartrent/pull/54) and [client API contract](https://github.com/ZacheryThomas/smartrent-py/pull/19) to the published SmartRent client. The card requires this branch’s actions. No extra Python package or Git dependency is required.

> [!WARNING]
> Guest codes grant physical access. Creation uses SmartRent’s unit endpoint and may affect several locks. Check the property’s rules before using this feature. Only use a trusted administrator session. The current build has been tested with synthetic credentials only.

## Dashboard setup

1. Install the integration from this branch and restart Home Assistant.
2. Copy [the card module](www/smartrent-guest-pins-card.js) into `/config/www/`. Only the JavaScript module belongs there.
3. Add `/local/smartrent-guest-pins-card.js` as a JavaScript module in the dashboard resources.
4. Add a manual card and replace the example lock entity.

```yaml
type: custom:smartrent-guest-pins-card
entity: lock.front_door
title: Guest PINs
```

The card lists existing guest credentials and supports creation, copying and deletion. Use the update action to change metadata or a schedule. Temporary date inputs use the browser’s local time. Recurring schedules use property wall-clock times. The card conceals PINs by default and hides a revealed PIN after 15 seconds.

## Actions

Target exactly one SmartRent lock by entity ID. The actions require an authenticated administrator context and a response. They remain disabled on Home Assistant versions that lack admin-only platform services.

| Action | Behavior |
| --- | --- |
| `smartrent.get_guest_codes` | Return guest PINs associated with the selected lock and the unit’s reported policy limits. |
| `smartrent.create_guest_code` | Request a server-generated permanent, temporary or recurring credential. Return the PIN only after a matching read-back. |
| `smartrent.update_guest_code` | Supply the guest’s `code_id` and fields to change. Omitted contact details are preserved. Changing schedule type requires the new schedule. |
| `smartrent.delete_guest_code` | Supply the guest’s `code_id`. Check that it disappears from the guest list. |

**A verified response means the change appeared in SmartRent’s API.** The lock can still be provisioning. If a request times out, refresh the guest list and check the official app before trying again. Removing the integration does not revoke codes.

List and create responses contain sensitive data. PINs stay out of entity attributes and dashboard configuration. Anyone with access to action responses, traces, developer tools or the clipboard may still see them. Avoid storing or forwarding responses. Keep shared kiosks out of administrator sessions.

## Development

Run the Python suite described in the [README](README.md) and the card harness with Node.js 18 or later.

```sh
node tests/test_guest_pins_card.mjs www/smartrent-guest-pins-card.js
```

The original policy manager, card, service definitions and tests came from [Alex’s commit](https://github.com/alex4108/homeassistant-smartrent/tree/e967aca). The local transport follows [the corresponding client commit](https://github.com/alex4108/smartrent-py/tree/3ad52c5). The integration performs one request per mutation, checks newly fetched guest data, and rejects ambiguous results.
