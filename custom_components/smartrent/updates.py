"""State recovery for smartrent-py 0.5.2."""

import asyncio
import json
import logging
import random

import websockets
from homeassistant.util.ssl import get_default_context
from smartrent.lock import DoorLock
from smartrent.thermostat import Thermostat
from smartrent.utils import SMARTRENT_WEBSOCKET_URI, Client, InvalidAuthError
from websockets.exceptions import ConnectionClosed, InvalidStatus

_LOGGER = logging.getLogger(__name__)
_SSL_CONTEXT = get_default_context()
_MAX_DELAY = 300.0
_HEALTHY_SECONDS = 30.0


def connect(client: Client):
    """Share bounded buffering and HA's SSL context across both socket paths."""
    uri = SMARTRENT_WEBSOCKET_URI.format(client._token)
    return websockets.connect(
        uri,
        additional_headers={"Authorization": f"Bearer {client._token}"},
        ping_interval=15,
        ping_timeout=10,
        close_timeout=5,
        max_queue=16,
        max_size=256 * 1024,
        **({"ssl": _SSL_CONTEXT} if uri.startswith("wss://") else {}),
    )


def parse_lock(self: DoorLock, data: dict) -> None:
    """A missing notification is not a change in bolt position."""
    self._name = data.get("name") or self._name
    for attr in data.get("attributes") or []:
        if not isinstance(attr, dict) or attr.get("state") is None:
            continue
        name = attr.get("name")
        if name == "locked" and attr["state"] in ("true", "false", True, False):
            self._locked = str(attr["state"]).lower() == "true"
        elif name == "notifications":
            self._notification = attr["state"]


def watch_attribute(device, attribute: str):
    """Read only pushes received since this command, ignoring REST mirrors."""
    reports = vars(device).setdefault("_push_reports", {})
    initial = reports.get(attribute)

    def read():
        report = reports.get(attribute)
        return None if report is initial else report[0]

    return read


def _apply_snapshot(device: Thermostat, data: dict) -> None:
    """Parse only supplied fields, using the same conversions as live events."""
    attrs = data.get("attributes")
    if not isinstance(attrs, list) or not any(
        isinstance(attr, dict) and attr.get("name") == "mode" and attr.get("state")
        for attr in attrs
    ):
        return

    device._name = data.get("name") or device._name
    for attr in attrs:
        if isinstance(attr, dict) and attr.get("state") is not None:
            device._update_parser(
                {"name": attr.get("name"), "last_read_state": attr["state"]}
            )


async def async_fetch_state(self: Thermostat | DoorLock) -> None:
    """Keep the last good state on partial REST responses, including reconnects."""
    revision = self._revision = object()
    data = await self._client.async_get_device_data(self._device_id)
    if self._revision is not revision:
        return  # A push or newer read arrived while REST was in flight.
    before = vars(self).copy()
    if isinstance(data, dict):
        if isinstance(data.get("online"), bool):
            self._online = data["online"]
        for key in ("battery_level", "battery_powered"):
            if key in data:
                setattr(self, f"_{key}", data[key])
        try:
            if isinstance(self, Thermostat):
                _apply_snapshot(self, data)
            else:
                parse_lock(self, data)
        except (ValueError, OverflowError):
            # Roll back all synchronous parser changes before notifying HA.
            vars(self).update(before)
            _LOGGER.warning(
                "Ignoring invalid thermostat reading for %s", self._device_id
            )
    if before != vars(self):
        await self._async_call_callbacks()


_subscribe = Client._subscribe_device_to_updater


def subscribe_device(self: Client, device) -> None:
    """Join once, even when several entities share the same device."""
    if device in self._subscribed_devices:
        return
    if self._ws is None:
        _subscribe(self, device)
        return

    self._subscribed_devices.add(device)
    ws = self._ws

    async def join() -> None:
        try:
            if self._ws is ws and device in self._subscribed_devices:
                await self._async_ws_joiner(ws, device)
        except ConnectionClosed:
            # The next connection joins all subscribed devices.
            return

    asyncio.create_task(join())


async def _dispatch(client: Client, raw) -> None:
    """Ignore unrelated Phoenix frames and isolate malformed device events."""
    try:
        message = json.loads(raw)
    except ValueError:
        return
    if not isinstance(message, list) or len(message) != 5:
        return
    _, _, topic, event, payload = message
    if event in ("phx_error", "phx_close") or (
        event == "phx_reply"
        and isinstance(payload, dict)
        and payload.get("status") == "error"
    ):
        raise InvalidAuthError("SmartRent channel closed or rejected")
    if (
        not isinstance(payload, dict)
        or not payload.get("type")
        or payload.get("last_read_state") is None
    ):
        return
    for device in tuple(client._subscribed_devices):
        if topic == f"devices:{device._device_id}":
            try:
                name = payload.get("name")
                if name == "locked":
                    state = str(payload["last_read_state"]).lower()
                    if state not in ("true", "false"):
                        return
                    payload["last_read_state"] = state
                device._revision = object()
                await device._update(payload)
                if name in (
                    "mode",
                    "fan_mode",
                    "heating_setpoint",
                    "cooling_setpoint",
                    "locked",
                ):
                    getter = getattr(device, f"get_{name}", None)
                    if getter:
                        # A new tuple distinguishes a repeated value from no event.
                        vars(device).setdefault("_push_reports", {})[name] = (getter(),)
            except (KeyError, TypeError, ValueError, OverflowError):
                _LOGGER.warning("Invalid event for device %s", device._device_id)


async def _catch_up(client: Client) -> None:
    """One failed REST request must not prevent other channels from rejoining."""
    devices = tuple(client._subscribed_devices)
    results = await asyncio.gather(
        *(device._async_fetch_state() for device in devices), return_exceptions=True
    )
    for device, result in zip(devices, results):
        if isinstance(result, Exception):
            _LOGGER.warning(
                "Catch-up failed for device %s (%s)",
                device._device_id,
                type(result).__name__,
            )


async def async_update_state_via_ws(self: Client) -> None:
    """Reconnect on clean or abnormal closes with bounded, resettable backoff."""
    loop = asyncio.get_running_loop()
    delay = 1.0
    reconnect = False
    while True:
        joined = None
        try:
            await self._async_refresh_token()
            async with connect(self) as ws:
                self._ws = ws
                try:
                    await self._async_ws_join_devices(
                        ws, tuple(self._subscribed_devices)
                    )
                    joined = loop.time()
                    if reconnect:
                        try:
                            async with asyncio.timeout(10):
                                await _catch_up(self)
                        except TimeoutError:
                            _LOGGER.warning(
                                "Timed out refreshing devices after reconnect"
                            )
                    async for raw in ws:
                        await _dispatch(self, raw)
                finally:
                    self._ws = None
        except Exception as exc:
            # Never log the socket URL, which contains the access token.
            if isinstance(exc, InvalidAuthError) or (
                isinstance(exc, InvalidStatus)
                and exc.response.status_code in (401, 403)
            ):
                self._token_exp_time = None
            _LOGGER.warning("Updater disconnected (%s)", type(exc).__name__)

        # An immediately rejected connection must still back off.
        if joined is not None and loop.time() - joined >= _HEALTHY_SECONDS:
            delay = 1.0
        reconnect = True
        await asyncio.sleep(min(delay + random.uniform(0, 0.5), _MAX_DELAY))
        delay = min(delay * 1.25, _MAX_DELAY)
