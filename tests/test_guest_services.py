"""Exercise HA service schemas and the access adapter without live credentials."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError

from custom_components.smartrent.access_manager import AccessOperationError
from custom_components.smartrent.guest_api import GuestAPI
from custom_components.smartrent.guest_services import _handle, register_guest_services


def response(data, status=200):
    result = AsyncMock(status=status)
    result.raise_for_status = Mock()
    result.json.return_value = data
    result.__aenter__.return_value = result
    return result


class TestGuestServices(IsolatedAsyncioTestCase):
    def setUp(self):
        self.entity = Mock(entity_id="lock.hall")
        self.entity.device._device_id = 7
        self.client = self.entity.device._client
        self.client._async_refresh_token = AsyncMock()
        self.client._token = "fake"
        self.session = self.client._aiohttp_session
        hass = Mock()
        register_guest_services(hass)
        self.calls = {
            c.args[1]: c.args for c in hass.services.async_register.call_args_list
        }

    def service(self, name, **fields):
        schema = self.calls[name][3]
        data = schema({"entity_id": "lock.hall", **fields})
        return Mock(service=name, data=data, context=Mock(user_id="admin"))

    def test_admin_response_only(self):
        self.assertEqual(len(self.calls), 4)
        for args in self.calls.values():
            self.assertTrue(args[2].keywords["admin_only"])
            self.assertEqual(args[4], SupportsResponse.ONLY)

    async def test_reject_broad_and_unattributed_targets(self):
        call = self.service("get_guest_codes")
        call.context.user_id = None
        with self.assertRaises(ServiceValidationError):
            await _handle(self.entity, call)
        for fields in (
            {"entity_id": "all"},
            {"entity_id": ["lock.hall", "lock.other"]},
            {"area_id": "hall"},
        ):
            with self.assertRaises(ServiceValidationError):
                await _handle(self.entity, self.service("get_guest_codes", **fields))
        self.session.get.assert_not_called()

    async def test_create_through_service_and_verify(self):
        guest = {
            "first_name": "Ada",
            "last_name": "Lovelace",
            "activation_type": "permanent",
            "email": "ada@example.test",
        }
        access = {
            "config": {"primary_device_id": 7, "max_guest_codes": 5},
            "guests": [],
        }
        code = {"id": 9, "device_id": 7, "code": "001234"}
        self.session.get.side_effect = [
            response([{"id": 1, "unit_id": 2, "devices": [{"id": 7}]}]),
            response(access),
            response({**access, "guests": [{**guest, "pin_codes": [code]}]}),
        ]
        self.session.request.return_value = response({"code": "001234"})
        result = await _handle(self.entity, self.service("create_guest_code", **guest))
        self.assertEqual(result["guest_code"]["pin"], "001234")
        self.assertTrue(result["verified"])
        request = self.session.request.call_args
        self.assertEqual(request.args[0], "POST")
        self.assertTrue(
            request.args[1].endswith("/units/2/resident-guest-access-codes")
        )
        self.assertEqual(request.kwargs["json"], guest)
        self.assertFalse(request.kwargs["allow_redirects"])

    async def test_write_failure_never_replays(self):
        self.session.request.return_value = response({}, 401)
        with self.assertRaises(AccessOperationError):
            await GuestAPI(self.client).async_delete_guest_access_code(1, 7, 9)
        self.session.request.assert_called_once()
        self.assertEqual(self.session.request.call_args.args[0], "DELETE")
        self.assertTrue(
            self.session.request.call_args.args[1].endswith("/hubs/1/devices/7/codes/9")
        )

    async def test_incomplete_snapshot_is_not_an_empty_guest_list(self):
        self.session.get.return_value = response({"config": {}})
        with self.assertRaises(AccessOperationError):
            await GuestAPI(self.client).async_get_unit_access(2)
