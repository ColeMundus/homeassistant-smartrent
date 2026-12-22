"""Platform for lock integration."""
import asyncio
import logging
from typing import Any, Optional, Union

from homeassistant.components.lock import LockEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType
from smartrent import DoorLock
from smartrent.utils import SmartRentError

from .const import CONFIGURATION_URL, PROPER_NAME
from .patches import async_log_no_echo, async_watch_late_echo
from .updates import watch_attribute

_LOGGER = logging.getLogger(__name__)

# Wait through the late-echo window without repeating an uncertain bolt command.
CONFIRM_TIMEOUT = 16.0
CONFIRM_POLL_INTERVAL = 0.5


async def async_setup_entry(hass, entry, async_add_entities):
    """Setup lock platform."""
    client = hass.data["smartrent"][entry.entry_id]
    locks = client.get_locks()
    for lock in locks:
        async_add_entities([SmartrentLock(lock)])


class SmartrentLock(LockEntity):
    def __init__(self, lock: DoorLock) -> None:
        super().__init__()
        self.device = lock
        self._pending: Optional[bool] = None

        self.device.start_updater()
        self.device.set_update_callback(self.async_schedule_update_ha_state)

    @property
    def should_poll(self):
        """Return the polling state, if needed."""
        return False

    @property
    def available(self) -> bool:
        """SmartRent reports the device offline while the hub is unreachable.

        Without this the entity keeps showing a stale lock state during a hub
        outage, which makes a dead integration look perfectly healthy.
        """
        return bool(self.device.get_online())

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return str(self.device._device_id)

    @property
    def name(self):
        """Return the display name of this lock."""
        return self.device._name

    @property
    def changed_by(self) -> Union[str, None]:
        return self.device.get_notification()

    @property
    def is_locked(self) -> Union[bool, None]:
        return self.device.get_locked()

    @property
    def is_locking(self) -> bool:
        return self._pending is True

    @property
    def is_unlocking(self) -> bool:
        return self._pending is False

    @property
    def is_jammed(self) -> Union[bool, None]:
        return "ALARM_TYPE_9" in str(self.device.get_notification())

    async def async_lock(self, **kwargs: Any):
        await self._async_set_locked(True)

    async def async_unlock(self, **kwargs: Any):
        await self._async_set_locked(False)

    async def _async_set_locked(self, locked: bool) -> None:
        """Send the command and confirm the hub actually applied it.

        Raises so callers see a failure instead of a silently dropped command.
        """
        action = "lock" if locked else "unlock"
        if self._pending is not None:
            raise HomeAssistantError("A lock command is already pending")
        reported = watch_attribute(self.device, "locked", None)
        self._pending = locked
        self.async_write_ha_state()
        try:
            await self.device.async_set_locked(locked)
            if not await self._async_confirm(locked, reported):
                raise HomeAssistantError(f"{self.name}: lock did not confirm {action}")
        except SmartRentError as err:
            raise HomeAssistantError(f"{self.name}: {action} failed: {err}") from err
        finally:
            self._pending = None
            self.async_write_ha_state()

    async def _async_wait_for_echo(
        self, locked: bool, timeout: float, reported
    ) -> bool:
        """Wait for the lock's own report that it reached ``locked``."""
        loop = asyncio.get_running_loop()
        started = loop.time()
        while loop.time() < started + timeout:
            if reported() is locked:
                _LOGGER.debug(
                    "TRACE confirm OK locked=%s via websocket echo in %.1fs",
                    locked,
                    loop.time() - started,
                )
                return True
            await asyncio.sleep(CONFIRM_POLL_INTERVAL)
        return False

    async def _async_confirm(self, locked: bool, reported) -> bool:
        """A lost acknowledgement does not mean the bolt failed to move."""
        sent_at = asyncio.get_running_loop().time()
        if await self._async_wait_for_echo(locked, CONFIRM_TIMEOUT, reported):
            return True

        await async_log_no_echo(self.device, f"confirm-timeout locked={locked}")
        if reported() is locked:
            return True
        _LOGGER.error("TRACE confirm FAILED locked=%s -- no echo", locked)
        self.hass.async_create_background_task(
            async_watch_late_echo(
                self.device,
                f"locked={locked}",
                reported,
                locked,
                sent_at,
            ),
            name=f"smartrent late echo locked={locked}",
        )
        return False

    @property
    def device_info(self):
        return dict(
            identifiers={("id", self.device._device_id)},
            name=str(self.name),
            manufacturer=PROPER_NAME,
            model=str(self.device.__class__.__name__),
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=CONFIGURATION_URL,
        )
