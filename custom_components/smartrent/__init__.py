"""Set up the SmartRent integration."""
import logging

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from smartrent.api import API
from smartrent.utils import InvalidAuthError

from .auth import persist_tokens
from .const import CONF_PASSWORD, CONF_USERNAME, DOMAIN, PLATFORMS, STARTUP_MESSAGE
from .guest_services import register_guest_services
from .patches import apply_patches
from .tracing import instrument, setup_file_log

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_LOGGER: logging.Logger = logging.getLogger(__package__)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register guest services once, independently of account reloads."""
    register_guest_services(hass)
    return True


async def _async_migrate_unique_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Preserve entity IDs and history when switching to string unique IDs."""
    registry = er.async_get(hass)

    @callback
    def migrate(entity: er.RegistryEntry):
        if entity.platform != DOMAIN or type(entity.unique_id) is not int:
            return None
        uid = str(entity.unique_id)
        if registry.async_get_entity_id(entity.domain, DOMAIN, uid):
            _LOGGER.warning("Skipping conflicting unique ID for %s", entity.entity_id)
            return None
        return {"new_unique_id": uid}

    await er.async_migrate_entries(hass, entry.entry_id, migrate)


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

    await _async_migrate_unique_ids(hass, entry)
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
