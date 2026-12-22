"""Non-interactive authentication for smartrent-py 0.5.2."""

import asyncio
import time

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from smartrent.utils import Client, InvalidAuthError

from .const import CONF_REFRESH_TOKEN, CONF_TOKEN


class TwoFactorRequired(InvalidAuthError):
    """A fresh code is required from the config flow."""


async def async_refresh_token(self: Client) -> None:
    """Share refreshes and never fall back to the library's stdin prompt."""
    if self._refresh_token_lock is None:
        self._refresh_token_lock = asyncio.Lock()
    async with self._refresh_token_lock:
        if self._token and (self._token_exp_time or 0) > time.time() + 60:
            return

        response = None
        if self._refresh_token:
            response = await self._async_refresh_tokens_via_refresh_token()
            if any(e.get("code") == "unauthorized" for e in response.get("errors", [])):
                response = None

        if response is None:
            response = await self._async_refresh_tokens_via_email()
            if challenge := response.get("tfa_api_token"):
                if not self._tfa_token:
                    raise TwoFactorRequired
                response = await self._async_refresh_tokens_via_tfa(
                    challenge, self._tfa_token
                )
                self._tfa_token = None

        if response.get("errors"):
            raise InvalidAuthError("SmartRent rejected the login")
        data = response.get("data") or response
        if not (
            data.get("access_token")
            and data.get("refresh_token")
            and isinstance(data.get("expires"), (float, int))
        ):
            raise ClientError("Incomplete SmartRent token response")

        self._token = data["access_token"]
        self._refresh_token = data["refresh_token"]
        self._token_exp_time = data["expires"]


def persist_tokens(hass: HomeAssistant, entry: ConfigEntry, client: Client) -> None:
    """Persist rotation before discovery or a later request can fail."""
    refresh = client._async_refresh_token
    client._refresh_token = entry.data.get(CONF_REFRESH_TOKEN)
    active = True

    def stop() -> None:
        nonlocal active
        active = False

    entry.async_on_unload(stop)

    async def refresh_and_save() -> None:
        previous = client._refresh_token
        try:
            await refresh()
        except InvalidAuthError:
            if active and client._token:
                entry.async_start_reauth(hass)
            raise
        # A late refresh from an old session must not overwrite a new login.
        if not active or previous != entry.data.get(CONF_REFRESH_TOKEN):
            return
        if client._refresh_token != previous or CONF_TOKEN in entry.data:
            data = dict(entry.data)
            data.pop(CONF_TOKEN, None)
            data[CONF_REFRESH_TOKEN] = client._refresh_token
            hass.config_entries.async_update_entry(entry, data=data)

    client._async_refresh_token = refresh_and_save
