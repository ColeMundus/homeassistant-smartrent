"""Config flow to configure the SmartRent integration."""

import logging
from typing import Any, Mapping, Optional

import voluptuous as vol
from aiohttp import ClientError
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_TOKEN, CONF_USERNAME
from homeassistant.helpers import aiohttp_client
from smartrent import Client
from smartrent.utils import InvalidAuthError

from .auth import TwoFactorRequired, async_refresh_token
from .const import CONF_REFRESH_TOKEN, DOMAIN

_LOGGER = logging.getLogger(__name__)

SMARTRENT_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_TOKEN): str,
    }
)


class SmartRentFlowHandler(config_entries.ConfigFlow, domain=DOMAIN):  # type: ignore
    """Handle a SmartRent config flow."""

    async def _show_form(self, step_id="", errors=None):
        """Show the form to the user."""
        return self.async_show_form(
            step_id=step_id, data_schema=SMARTRENT_SCHEMA, errors=errors or {}
        )

    async def _async_login(
        self, user_input: Mapping[str, Any]
    ) -> tuple[dict[str, str], Optional[dict[str, Any]]]:
        """Log in; return (errors, entry data to store)."""
        session = aiohttp_client.async_get_clientsession(self.hass)
        try:
            client = Client(
                user_input[CONF_USERNAME],
                user_input[CONF_PASSWORD],
                session,
                tfa_token=user_input.get(CONF_TOKEN),
            )
            await async_refresh_token(client)
        except TwoFactorRequired:
            return {"base": "tfa_not_provided"}, None
        except InvalidAuthError:
            return {"base": "invalid_auth"}, None
        except (ClientError, TimeoutError):
            return {"base": "cannot_connect"}, None

        # The 2FA code is spent; the refresh token is what logs in from now on.
        data = {k: v for k, v in user_input.items() if k != CONF_TOKEN}
        data[CONF_REFRESH_TOKEN] = client._refresh_token
        return {}, data

    async def async_step_import(self, import_config):
        """Import a config entry from configuration.yaml."""
        return await self.async_step_user(import_config)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]):
        """Start reauth when SmartRent rejects the stored login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        """Ask for credentials and a fresh 2FA code."""
        if not user_input:
            return await self._show_form(step_id="reauth_confirm")

        if user_input[CONF_USERNAME] != self._get_reauth_entry().data[CONF_USERNAME]:
            return await self._show_form("reauth_confirm", {"base": "wrong_account"})
        errors, data = await self._async_login(user_input)
        if errors:
            return await self._show_form(step_id="reauth_confirm", errors=errors)

        return self.async_update_reload_and_abort(self._get_reauth_entry(), data=data)

    async def async_step_user(self, user_input=None):
        """Handle the start of the config flow."""
        if not user_input:
            _LOGGER.info("no user input. showing user form")
            return await self._show_form(step_id="user")

        await self.async_set_unique_id(user_input[CONF_USERNAME])
        self._abort_if_unique_id_configured()

        errors, data = await self._async_login(user_input)
        if errors:
            return await self._show_form(step_id="user", errors=errors)

        _LOGGER.info("created entry!")
        return self.async_create_entry(title=user_input[CONF_USERNAME], data=data)
