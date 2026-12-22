"""Observe SmartRent events using the configured Home Assistant log level."""

import functools
import logging
import time

from smartrent.device import Device
from smartrent.lock import DoorLock
from smartrent.thermostat import Thermostat
from smartrent.utils import Client

_LOGGER = logging.getLogger(__name__)

_instrumented = False

# Populated by the instrumentation below.
_ws_connects = 0
_last_ws_connect: float | None = None
_last_ws_event: float | None = None


def _ttl(client: Client) -> str:
    """Human-readable remaining access-token lifetime."""
    exp = getattr(client, "_token_exp_time", None)
    if not exp:
        return "ttl=unknown"
    return f"ttl={exp - time.time():+.0f}s"


def ws_status() -> str:
    """Describe the updater socket, to tell a dead socket from a silent hub.

    Temperature and humidity reports arrive every few minutes, so a last event
    far older than that means the socket stopped delivering.
    """
    if _last_ws_connect is None:
        return "never connected"
    now = time.monotonic()
    connected = f"connected {now - _last_ws_connect:.0f}s ago"
    if _last_ws_event is None:
        return f"{connected}, no events yet"
    return f"{connected}, last event {now - _last_ws_event:.0f}s ago"


def _wrap_fetch_state(device_class):
    """Log device online/offline transitions and fetch latency."""
    original = device_class._async_fetch_state

    @functools.wraps(original)
    async def wrapper(self: Device):
        before = self._online
        started = time.monotonic()
        try:
            result = await original(self)
        except Exception as exc:
            _LOGGER.warning(
                "TRACE fetch FAILED dev=%s (%s) after %.0fms: %s",
                self._device_id,
                self._name,
                (time.monotonic() - started) * 1000,
                type(exc).__name__,
            )
            raise
        elapsed = (time.monotonic() - started) * 1000
        if before != self._online:
            _LOGGER.debug(
                "TRACE online CHANGED dev=%s (%s) %s -> %s",
                self._device_id,
                self._name,
                before,
                self._online,
            )
        else:
            _LOGGER.debug(
                "TRACE fetch ok dev=%s (%s) online=%s in %.0fms",
                self._device_id,
                self._name,
                self._online,
                elapsed,
            )
        return result

    device_class._async_fetch_state = wrapper


def _wrap_refresh_token():
    """Log every token refresh with the before/after lifetime."""
    original = Client._async_refresh_token

    @functools.wraps(original)
    async def wrapper(self: Client):
        before_exp = getattr(self, "_token_exp_time", None)
        before_token = getattr(self, "_token", None)
        started = time.monotonic()
        try:
            return await original(self)
        finally:
            after_exp = getattr(self, "_token_exp_time", None)
            rotated = getattr(self, "_token", None) != before_token
            _LOGGER.debug(
                "TRACE token refresh: rotated=%s ttl %s -> %s in %.0fms",
                rotated,
                f"{before_exp - time.time():+.0f}s" if before_exp else "unknown",
                f"{after_exp - time.time():+.0f}s" if after_exp else "unknown",
                (time.monotonic() - started) * 1000,
            )

    Client._async_refresh_token = wrapper


def _wrap_ws_join_devices():
    """Record intervals between updater connections."""
    original = Client._async_ws_join_devices

    @functools.wraps(original)
    async def wrapper(self: Client, ws, devices):
        global _ws_connects, _last_ws_connect
        _ws_connects += 1
        now = time.monotonic()
        if _last_ws_connect is None:
            gap = "first connect this session"
        else:
            gap = f"previous connection lasted {now - _last_ws_connect:.0f}s"
        _last_ws_connect = now
        _LOGGER.debug(
            "TRACE updater websocket CONNECTED (#%s this session, %s, %s devices, %s)",
            _ws_connects,
            gap,
            len(devices),
            _ttl(self),
        )
        return await original(self, ws, devices)

    Client._async_ws_join_devices = wrapper


def _wrap_device_update():
    """Remember when the updater socket last delivered an event."""
    original = Device._update

    @functools.wraps(original)
    async def wrapper(self: Device, event):
        global _last_ws_event
        _last_ws_event = time.monotonic()
        return await original(self, event)

    Device._update = wrapper


def instrument() -> None:
    """Attach the observational wrappers. Safe to call more than once."""
    global _instrumented
    if _instrumented:
        return

    _wrap_fetch_state(Device)
    _wrap_fetch_state(Thermostat)
    _wrap_fetch_state(DoorLock)
    _wrap_refresh_token()
    _wrap_ws_join_devices()
    _wrap_device_update()

    _instrumented = True
    _LOGGER.info("SmartRent diagnostic instrumentation attached")
