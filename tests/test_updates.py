"""Regression tests against the real smartrent-py client, with no network."""

import asyncio
import json
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from smartrent import Client, Thermostat

from custom_components.smartrent.patches import apply_patches


class TestUpdates(IsolatedAsyncioTestCase):
    def setUp(self):
        apply_patches()
        self.client = Client("user", "password", Mock())
        self.device = Thermostat(7, self.client)
        self.device._name = "Hall"
        self.device._mode = "heat"
        self.device._online = True
        self.device._battery_level = 80
        self.device._heating_setpoint = 68
        self.callback = Mock()
        self.device.set_update_callback(self.callback)
        self.client.async_get_device_data = AsyncMock()

    async def test_unnamed_thermostat(self):
        self.client.async_get_device_data.return_value = {
            "attributes": [{"name": "mode", "state": "cool"}]
        }
        await self.device._async_fetch_state()
        self.assertEqual(self.device.get_name(), "Hall")
        self.assertEqual(self.device.get_mode(), "cool")
        self.assertEqual(self.device.get_heating_setpoint(), 68)
        self.assertTrue(self.device.get_online())
        self.callback.assert_called_once()

    async def test_partial_snapshot_keeps_last_good_reading(self):
        for snapshot in (
            {"errors": [{"code": "unavailable"}]},
            {"name": "Changed", "attributes": []},
            {"attributes": [{"name": "current_temp", "state": 75}]},
            {"attributes": [{"name": "mode", "state": None}]},
            {
                "attributes": [
                    {"name": "mode", "state": "cool"},
                    {"name": "current_temp", "state": "bad"},
                ]
            },
        ):
            with self.subTest(snapshot=snapshot):
                self.client.async_get_device_data.return_value = snapshot
                await self.device._async_fetch_state()
                self.assertEqual(self.device.get_mode(), "heat")
                self.assertEqual(self.device.get_battery_level(), 80)
                self.assertTrue(self.device.get_online())
                self.callback.assert_not_called()

    async def test_offline_without_attributes(self):
        self.client.async_get_device_data.return_value = {"online": False}
        await self.device._async_fetch_state()
        self.assertFalse(self.device.get_online())
        self.assertEqual(self.device.get_mode(), "heat")
        self.callback.assert_called_once()

    async def test_newer_read_wins_and_restores_availability(self):
        self.device._online = False

        async def older(_):
            self.client.async_get_device_data.side_effect = None
            self.client.async_get_device_data.return_value = {"online": True}
            await self.device._async_fetch_state()
            return {"online": False}

        self.client.async_get_device_data.side_effect = older
        await self.device._async_fetch_state()
        self.assertTrue(self.device.get_online())
        self.callback.assert_called_once()

    async def test_push_during_slow_rest_read_wins(self):
        async def slow_read(_):
            from custom_components.smartrent.updates import _dispatch

            self.client._subscribed_devices.add(self.device)
            await _dispatch(self.client, event("cool"))
            return {"attributes": [{"name": "mode", "state": "heat"}]}

        self.client.async_get_device_data.side_effect = slow_read
        await self.device._async_fetch_state()
        self.assertEqual(self.device.get_mode(), "cool")
        self.callback.assert_called_once()

    async def test_reconnect_isolates_bad_device_and_joins_late_subscriber(self):
        client = self.client
        client._async_refresh_token = AsyncMock()
        client._updater_task = Mock()
        broken = Mock(_device_id=9)
        broken._async_fetch_state = AsyncMock(side_effect=KeyError("name"))
        client._subscribed_devices.add(broken)
        first = MockSocket()
        second = MockSocket()
        late = self.device

        async def frames():
            late.start_updater()
            late.start_updater()  # Climate and sensor share one device.
            await asyncio.wait_for(second.late_join.wait(), 1)
            yield "invalid json"
            yield event("cool")
            raise asyncio.CancelledError

        second.frames = frames
        with (
            patch(
                "custom_components.smartrent.updates.connect",
                side_effect=[first, second],
            ),
            patch("asyncio.sleep", new_callable=AsyncMock) as sleep,
        ):
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(client._async_update_state_via_ws(), 2)
        self.assertEqual(second.topics, ["devices:9", "devices:7"])
        broken._async_fetch_state.assert_awaited_once()
        sleep.assert_awaited_once()
        self.assertIsNone(client._ws)
        self.assertEqual(late.get_mode(), "cool")

    async def test_diagnostics_are_opt_in_and_omit_raw_attributes(self):
        from custom_components.smartrent import patches

        self.client.async_get_device_data.return_value = {
            "online": True,
            "attributes": [{"name": "private", "state": "sensitive"}],
        }
        with self.assertLogs(patches._LOGGER, level="WARNING"):
            await patches.async_log_no_echo(self.device, "test")
        self.client.async_get_device_data.assert_not_called()
        with self.assertLogs(patches._LOGGER, level="DEBUG") as logs:
            await patches.async_log_cloud_state(self.device, "test")
        self.assertNotIn("sensitive", str(logs.output))
        self.assertIn("online=True", str(logs.output))

    async def test_bounded_socket(self):
        from custom_components.smartrent.updates import connect

        with patch("websockets.connect") as ws:
            connect(self.client)
        kwargs = ws.call_args.kwargs
        self.assertEqual(kwargs["max_queue"], 16)
        self.assertEqual(kwargs["max_size"], 256 * 1024)
        self.assertIsNotNone(kwargs["ssl"])


def event(mode):
    payload = {"type": "attribute", "name": "mode", "last_read_state": mode}
    return json.dumps([None, None, "devices:7", "update", payload])


class MockSocket:
    def __init__(self):
        self.topics = []
        self.late_join = asyncio.Event()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass

    async def send(self, raw):
        topic = json.loads(raw)[2]
        self.topics.append(topic)
        if topic == "devices:7":
            self.late_join.set()

    def __aiter__(self):
        return self.frames()

    async def frames(self):
        yield "[]"
