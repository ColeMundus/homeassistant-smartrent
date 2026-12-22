"""Session rotation, including the first setup after authentication."""

import asyncio
import time
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from smartrent import Client

from custom_components.smartrent.auth import TwoFactorRequired, persist_tokens
from custom_components.smartrent.config_flow import SmartRentFlowHandler
from custom_components.smartrent.patches import apply_patches


def tokens(refresh):
    return {
        "access_token": "access",
        "refresh_token": refresh,
        "expires": time.time() + 900,
    }


class TestSession(IsolatedAsyncioTestCase):
    def setUp(self):
        apply_patches()
        self.hass = Mock()
        self.entry = Mock(data={"refresh_token": "previous"})
        self.client = Client("user", "password", Mock())
        self.client._async_refresh_tokens_via_email = AsyncMock()
        self.refresh = AsyncMock(return_value=tokens("next"))
        self.client._async_refresh_tokens_via_refresh_token = self.refresh
        self.save = self.hass.config_entries.async_update_entry
        self.save.side_effect = lambda entry, data: setattr(entry, "data", data)
        persist_tokens(self.hass, self.entry, self.client)

    async def test_restart_and_concurrent_rotations(self):
        await asyncio.gather(*(self.client._async_refresh_token() for _ in range(5)))
        self.refresh.assert_awaited_once()
        self.client._async_refresh_tokens_via_email.assert_not_called()
        self.save.assert_called_once_with(self.entry, data={"refresh_token": "next"})
        self.client._token_exp_time = None
        self.refresh.return_value = {"data": tokens("third")}
        await self.client._async_refresh_token()
        self.assertEqual(self.entry.data["refresh_token"], "third")
        self.entry.add_update_listener.assert_not_called()

    async def test_rejected_token_requires_interactive_reauth(self):
        self.refresh.return_value = {"errors": [{"code": "unauthorized"}]}
        self.client._async_refresh_tokens_via_email.return_value = {
            "tfa_api_token": "x"
        }
        with patch("builtins.input", side_effect=AssertionError):
            with self.assertRaises(TwoFactorRequired):
                await self.client._async_refresh_token()
        self.save.assert_not_called()

    async def test_old_session_cannot_replace_reauth(self):
        self.entry.async_on_unload.call_args.args[0]()
        await self.client._async_refresh_token()
        self.save.assert_not_called()

    async def test_transient_error_does_not_replay_password(self):
        self.refresh.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            await self.client._async_refresh_token()
        self.client._async_refresh_tokens_via_email.assert_not_called()
        self.save.assert_not_called()

    async def test_config_flow_exchanges_code_once(self):
        flow = SmartRentFlowHandler()
        flow.hass = self.hass
        with (
            patch("homeassistant.helpers.aiohttp_client.async_get_clientsession"),
            patch.object(
                Client,
                "_async_refresh_tokens_via_email",
                return_value={"tfa_api_token": "x"},
            ),
            patch.object(
                Client, "_async_refresh_tokens_via_tfa", return_value=tokens("first")
            ) as tfa,
        ):
            errors, data = await flow._async_login(
                {"username": "user", "password": "pass", "token": "once"}
            )
        tfa.assert_awaited_once_with("x", "once")
        self.assertFalse(errors)
        self.assertNotIn("token", data)
        self.assertEqual(data["refresh_token"], "first")
