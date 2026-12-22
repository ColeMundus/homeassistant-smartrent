"""Discover devices on hubs and in units without duplicating entities."""

import logging

from aiohttp import ClientError
from smartrent.utils import (
    SMARTRENT_BASE_URI,
    SMARTRENT_DEVICE_URI,
    SMARTRENT_HUBS_ID_URI,
    SMARTRENT_HUBS_URI,
    Client,
    InvalidAuthError,
)

_LOGGER = logging.getLogger(__name__)
_UNIT_DEVICES = SMARTRENT_BASE_URI + "units/{}/devices"


async def async_get(client: Client, url: str):
    """Retry a rejected read once, even when local expiry is in the future."""
    for attempt in range(2):
        await client._async_refresh_token()
        token = client._token
        async with client._aiohttp_session.get(
            url, headers={"authorization": f"Bearer {token}"}
        ) as response:
            if response.status not in (401, 403):
                response.raise_for_status()
                return await response.json()
            if response.status == 403 or attempt:
                raise InvalidAuthError("SmartRent denied a device request")
            if token == client._token:
                client._token_exp_time = None


async def _records(client: Client, url: str) -> list[dict]:
    records: list[dict] = []
    for page in range(1, 101):
        data = await async_get(client, url if page == 1 else f"{url}?page={page}")
        if isinstance(data, list):
            return records + data
        if not isinstance(data, dict) or not isinstance(data.get("records"), list):
            raise ClientError("Invalid SmartRent device list")
        records.extend(data["records"])
        pages = data.get("total_pages", 1)
        if not isinstance(pages, int) or page >= pages or not data["records"]:
            return records
    raise ClientError("Unexpected number of SmartRent device pages")


async def async_get_devices_data(self: Client) -> list[dict]:
    """Prefer hub records. Some thermostats only appear on the unit endpoint."""
    hubs = await _records(self, SMARTRENT_HUBS_URI)
    devices = []
    units = set()
    for hub in hubs:
        devices.extend(await _records(self, SMARTRENT_HUBS_ID_URI.format(hub["id"])))
        if hub.get("unit_id"):
            units.add(str(hub["unit_id"]))

    for unit in sorted(units):
        try:
            devices.extend(await _records(self, _UNIT_DEVICES.format(unit)))
        except (ClientError, InvalidAuthError, TimeoutError, ValueError) as exc:
            _LOGGER.warning("Skipping optional unit discovery (%s)", type(exc).__name__)

    unique: dict[int, dict] = {}
    for device in devices:
        if not isinstance(device, dict) or not str(device.get("id")).isdecimal():
            continue
        if device.get("type") not in (
            "thermostat",
            "entry_control",
            "switch_binary",
            "switch_multilevel",
            "sensor_notification",
        ):
            continue
        if device.get("type") == "sensor_notification" and not isinstance(
            device.get("attributes"), list
        ):
            continue
        unique.setdefault(int(device["id"]), device)
    return list(unique.values())


async def async_get_device_data(self: Client, id: int) -> dict:
    """Do not let HTTP error bodies reach the device parsers."""
    data = await async_get(self, SMARTRENT_DEVICE_URI.format(id))
    if not isinstance(data, dict) or data.get("errors"):
        raise ClientError("Invalid SmartRent device response")
    return data
