"""Platform for climate integration."""
import asyncio
import logging
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from homeassistant.components.climate import ClimateEntity
from homeassistant.components.climate.const import (
    ATTR_HVAC_MODE,
    FAN_AUTO,
    FAN_ON,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceEntryType
from smartrent import Thermostat
from smartrent.utils import SmartRentError

from .const import CONFIGURATION_URL, DOMAIN, PROPER_NAME
from .patches import async_log_no_echo, async_watch_late_echo
from .updates import watch_attribute

_LOGGER = logging.getLogger(__name__)

# HomeKit and voice assistants can send several rapid setpoint updates in a
# row (e.g. dragging a slider), so confirmation here is non-blocking -- it
# never delays the service call the way the lock's does. It only verifies,
# in the background, that SmartRent's cloud accepting the command actually
# meant the physical hub applied it, which is not the same thing: a command
# can get a clean "ok" from the cloud and never reach the hardware if the hub
# itself is unresponsive.
CONFIRM_TIMEOUT = 6.0
RESEND_CONFIRM_TIMEOUT = 10.0
CONFIRM_POLL_INTERVAL = 0.5

HA_HVAC_MODE_TO_SMARTRENT = {
    HVACMode.COOL: "cool",
    HVACMode.HEAT: "heat",
    HVACMode.OFF: "off",
    HVACMode.HEAT_COOL: "auto",
}
SMARTRENT_HVAC_MODE_TO_HA = {
    value: key for key, value in HA_HVAC_MODE_TO_SMARTRENT.items()
}
HA_HVAC_ACTION_TO_SMARTRENT = {
    HVACAction.COOLING: "cooling",
    HVACAction.HEATING: "heating",
    HVACAction.OFF: "off",
}
SMARTRENT_HVAC_ACTION_TO_HA = {
    value: key for key, value in HA_HVAC_ACTION_TO_SMARTRENT.items()
}

HA_FAN_TO_SMART_RENT = {FAN_ON: "on", FAN_AUTO: "auto"}
SMARTRENT_FAN_TO_HA = {value: key for key, value in HA_FAN_TO_SMART_RENT.items()}

SUPPORT_FAN = [FAN_ON, FAN_AUTO]
SUPPORT_HVAC = [HVACMode.HEAT, HVACMode.COOL, HVACMode.OFF, HVACMode.HEAT_COOL]


@dataclass(frozen=True)
class _Command:
    """A request and its own view of subsequent device reports."""

    attribute: str
    target: object
    send: Callable[[], Awaitable[None]]
    reported: Callable[[], object]

    def __str__(self) -> str:
        return f"{self.attribute}={self.target}"


async def async_setup_entry(hass, entry, async_add_entities):
    """Setup climate platform."""
    client = hass.data[DOMAIN][entry.entry_id]
    thermostats = client.get_thermostats()
    for thermostat in thermostats:
        async_add_entities([SmartrentThermostat(thermostat)])


class SmartrentThermostat(ClimateEntity):
    def __init__(self, thermo: Thermostat) -> None:
        super().__init__()
        self.device = thermo
        self._latest_command: dict[str, _Command] = {}

        self.device.start_updater()
        self.device.set_update_callback(self.async_schedule_update_ha_state)

    @property
    def should_poll(self):
        """Return the polling state, if needed."""
        return False

    @property
    def available(self) -> bool:
        """SmartRent reports the device offline while the hub is unreachable.

        Without this the entity keeps showing a stale setpoint during a hub
        outage, which makes a dead integration look perfectly healthy.
        """
        return bool(self.device.get_online())

    @property
    def unique_id(self) -> str:
        """Return a unique ID."""
        return str(self.device._device_id)

    @property
    def name(self):
        """Return the display name of this thermostat."""
        return self.device._name

    @property
    def supported_features(self):
        """Return the list of supported features."""

        # HA validates the target before applying a requested mode change.
        features = (
            ClimateEntityFeature.TURN_ON
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TARGET_TEMPERATURE_RANGE
            | ClimateEntityFeature.TARGET_TEMPERATURE
        )
        if self.device.get_fan_mode():
            features |= ClimateEntityFeature.FAN_MODE
        return features

    @property
    def native_temperature_unit(self):
        """Return the unit of measurement."""
        return UnitOfTemperature.FAHRENHEIT

    @property
    def native_current_temperature(self):
        return self.device.get_current_temp()

    @property
    def native_target_temperature_high(self):
        return self.device.get_cooling_setpoint()

    @property
    def native_target_temperature_low(self):
        return self.device.get_heating_setpoint()

    @property
    def native_target_temperature(self):
        """Return the temperature we try to reach."""
        if self.device.get_mode() == "cool":
            return self.device.get_cooling_setpoint()
        elif self.device.get_mode() == "heat":
            return self.device.get_heating_setpoint()
        return None

    # Older HA releases read the original property names.
    if not hasattr(ClimateEntity, "native_temperature_unit"):
        temperature_unit = native_temperature_unit
        current_temperature = native_current_temperature
        target_temperature_high = native_target_temperature_high
        target_temperature_low = native_target_temperature_low
        target_temperature = native_target_temperature

    @property
    def target_temperature_step(self):
        """Return the supported step of target temperature."""
        return 1

    @property
    def min_temp(self):
        """Return the minimum temperature."""
        return 60

    @property
    def max_temp(self):
        """Return the maximum temperature."""
        return 90

    @property
    def current_humidity(self):
        return self.device.get_current_humidity()

    @property
    def hvac_mode(self):
        """Return current operation ie. heat, cool, idle."""
        smartrent_hvac_mode = self.device.get_mode()

        return SMARTRENT_HVAC_MODE_TO_HA.get(smartrent_hvac_mode, None)

    @property
    def hvac_modes(self):
        """Return the list of available operation modes."""
        return SUPPORT_HVAC

    async def _async_send(
        self, attribute: str, target: object, send: Callable[[], Awaitable[None]]
    ) -> None:
        """Start observing before sending so fast echoes are not lost."""
        command = _Command(
            attribute, target, send, watch_attribute(self.device, attribute)
        )
        self._latest_command[attribute] = command
        try:
            await send()
        except SmartRentError as err:
            raise HomeAssistantError(f"{self.name}: {command} failed: {err}") from err

        self.hass.async_create_task(
            self._async_confirm_background(command),
            name=f"smartrent confirm {command}",
        )

    async def async_will_remove_from_hass(self) -> None:
        """Prevent an outstanding confirmation from resending after unload."""
        self._latest_command.clear()
        self.device.unset_update_callback(self.async_schedule_update_ha_state)
        await super().async_will_remove_from_hass()

    async def _async_confirm_background(self, command: _Command) -> None:
        """Stop on any newer command or device report, including manual edits."""
        loop = asyncio.get_running_loop()
        sent_at = loop.time()

        def finished() -> bool:
            if self._latest_command.get(command.attribute) is not command:
                return True
            actual = command.reported()
            if actual is None:
                return False
            if actual == command.target:
                _LOGGER.debug("TRACE confirm OK %s via websocket echo", command)
            else:
                _LOGGER.warning("Device reported %s after %s", actual, command)
            return True

        for attempt, timeout in enumerate((CONFIRM_TIMEOUT, RESEND_CONFIRM_TIMEOUT)):
            deadline = loop.time() + timeout
            while loop.time() < deadline:
                if finished():
                    return
                await asyncio.sleep(CONFIRM_POLL_INTERVAL)
            if finished():
                return
            if attempt == 0:
                await async_log_no_echo(self.device, f"confirm-timeout {command}")
                if finished():
                    return
                try:
                    await command.send()
                except (SmartRentError, OSError) as err:
                    _LOGGER.error(
                        "Resend failed for %s (%s)", command, type(err).__name__
                    )
                    return

        _LOGGER.error("No device report after resending %s", command)
        self.hass.async_create_background_task(
            async_watch_late_echo(
                self.device, str(command), command.reported, command.target, sent_at
            ),
            name=f"smartrent late echo {command}",
        )

    async def async_set_hvac_mode(self, hvac_mode):
        """Set a supported operating mode."""
        mode = HA_HVAC_MODE_TO_SMARTRENT[hvac_mode]
        await self._async_send("mode", mode, lambda: self.device.async_set_mode(mode))

    @property
    def hvac_action(self) -> Optional[HVACAction]:
        """Return the current running hvac operation ie. cooling, heating, off"""
        return SMARTRENT_HVAC_ACTION_TO_HA.get(self.device.get_operating_state())

    async def _async_set_cooling_setpoint(self, value) -> None:
        value = round(float(value))
        await self._async_send(
            "cooling_setpoint",
            value,
            lambda: self.device.async_set_cooling_setpoint(value),
        )

    async def _async_set_heating_setpoint(self, value) -> None:
        value = round(float(value))
        await self._async_send(
            "heating_setpoint",
            value,
            lambda: self.device.async_set_heating_setpoint(value),
        )

    async def async_set_temperature(self, **kwargs):
        """Route the setpoint using the requested mode while its echo is pending."""
        requested = kwargs.get(ATTR_HVAC_MODE)
        current = self.device.get_mode()
        mode = HA_HVAC_MODE_TO_SMARTRENT[requested] if requested else current
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is not None and mode not in ("heat", "cool"):
            raise ServiceValidationError(
                "Choose heat or cool for one target, or set both range limits."
            )
        if requested and mode != current:
            await self.async_set_hvac_mode(requested)
        if temperature is not None:
            if mode == "cool":
                await self._async_set_cooling_setpoint(temperature)
            else:
                await self._async_set_heating_setpoint(temperature)
        if (high := kwargs.get("target_temp_high")) is not None:
            await self._async_set_cooling_setpoint(high)
        if (low := kwargs.get("target_temp_low")) is not None:
            await self._async_set_heating_setpoint(low)

    @property
    def fan_mode(self):
        """Return the fan setting."""
        smartrent_fan_mode = self.device.get_fan_mode()

        return SMARTRENT_FAN_TO_HA.get(smartrent_fan_mode, None)

    async def async_set_fan_mode(self, fan_mode):
        """Set fan mode."""
        mode = HA_FAN_TO_SMART_RENT[fan_mode]
        await self._async_send(
            "fan_mode", mode, lambda: self.device.async_set_fan_mode(mode)
        )

    @property
    def fan_modes(self):
        """List of available fan modes."""
        return SUPPORT_FAN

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
