"""Set up the SmartRent integration."""
import logging

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from smartrent.api import API
from smartrent.utils import InvalidAuthError

from .auth import persist_tokens
from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN, PLATFORMS, STARTUP_MESSAGE
from .patches import apply_patches
from .tracing import instrument, setup_file_log

_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    """Set up this integration using UI."""
    # Fixes for smartrent-py 0.5.2 live in patches.py rather than in
    # site-packages so they survive container image updates.
    apply_patches()

    # Read-only tracing, so an intermittent failure leaves evidence behind.
    await hass.async_add_executor_job(setup_file_log, hass.config.config_dir)
    instrument()

    if hass.data.get(DOMAIN) is None:
        hass.data.setdefault(DOMAIN, {})
        _LOGGER.info(STARTUP_MESSAGE)

    api = API(
        entry.data[CONF_USERNAME],
        entry.data[CONF_PASSWORD],
        async_get_clientsession(hass),
    )
    persist_tokens(hass, entry, api.client)
    try:
        await api.async_fetch_devices()
    except InvalidAuthError as exception:
        raise ConfigEntryAuthFailed("SmartRent login expired") from exception
    except (ClientError, TimeoutError) as exception:
        raise ConfigEntryNotReady from exception

    hass.data[DOMAIN][entry.entry_id] = api

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Handle removal of an entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unloaded:
        api: API = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
        if api is not None:
            for device in api.get_device_list():
                device.stop_updater()

    return unloaded
