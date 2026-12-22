"""Test both device listing formats with the installed API."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from smartrent.api import API
from smartrent.utils import InvalidAuthError

from custom_components.smartrent.patches import apply_patches


def response(data=None, status=200):
    result = AsyncMock(status=status)
    result.raise_for_status = Mock()
    result.json.return_value = data
    result.__aenter__.return_value = result
    return result


class TestDiscovery(IsolatedAsyncioTestCase):
    def setUp(self):
        apply_patches()
        self.session = Mock()
        self.api = API("user", "pass", self.session)
        self.api.client._async_refresh_token = AsyncMock()
        self.hub = {"id": 1, "unit_id": 2}

    async def test_merge_pages_and_load_missing_thermostat(self):
        self.session.get.side_effect = [
            response([self.hub, {"id": 3, "unit_id": 2}]),
            response([{"id": 5, "type": "unsupported"}]),
            response([]),
            response(
                {"records": [{"id": "5", "type": "thermostat"}], "total_pages": 2}
            ),
            response({"records": [{"id": 6, "type": "thermostat"}], "total_pages": 2}),
            response(
                {"name": "Office", "attributes": [{"name": "mode", "state": "off"}]}
            ),
            response(
                {"name": "Hall", "attributes": [{"name": "mode", "state": "cool"}]}
            ),
        ]
        await self.api.async_fetch_devices()
        self.assertEqual(
            [t.get_name() for t in self.api.get_thermostats()], ["Office", "Hall"]
        )
        self.assertTrue(
            self.session.get.call_args_list[4]
            .args[0]
            .endswith("/units/2/devices?page=2")
        )

    async def test_optional_unit_denied_keeps_hub(self):
        device = {"id": 5, "type": "thermostat"}
        self.session.get.side_effect = [
            response([self.hub]),
            response([device]),
            response(status=403),
        ]
        self.assertEqual(await self.api.client.async_get_devices_data(), [device])

    async def test_auth_rejection_retries_only_once(self):
        self.session.get.side_effect = [response(status=401), response(status=401)]
        with self.assertRaises(InvalidAuthError):
            await self.api.client.async_get_devices_data()
        self.assertEqual(self.session.get.call_count, 2)
