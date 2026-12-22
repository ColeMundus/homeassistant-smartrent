"""Home Assistant registry and climate compatibility."""

from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from homeassistant.components.climate import HVACMode
from smartrent import Client, Thermostat

from custom_components.smartrent import _async_migrate_unique_ids
from custom_components.smartrent.climate import SmartrentThermostat
from custom_components.smartrent.patches import apply_patches


class TestEntities(IsolatedAsyncioTestCase):
    async def test_migrate_in_place_and_skip_duplicates(self):
        registry = Mock()
        entry = Mock(entry_id="account")
        rows = [
            Mock(platform="smartrent", domain="climate", unique_id=uid, entity_id=name)
            for uid, name in (
                (7, "climate.custom"),
                ("8", "climate.other"),
                (9, "climate.conflict"),
            )
        ]
        items = registry.entities
        items.get_entries_for_config_entry_id.return_value = rows
        registry.async_get_entity_id.side_effect = [None, "climate.existing"]
        with patch(
            "homeassistant.helpers.entity_registry.async_get", return_value=registry
        ):
            await _async_migrate_unique_ids(Mock(), entry)
        items.get_entries_for_config_entry_id.assert_called_once_with("account")
        registry.async_update_entity.assert_called_once_with(
            "climate.custom", new_unique_id="7"
        )

    async def test_mode_with_temperature_uses_requested_mode_until_echo(self):
        apply_patches()
        client = Client("user", "pass", Mock())
        device = Thermostat(7, client)
        device._mode = "heat"
        device._heating_setpoint = 69
        device._cooling_setpoint = 75
        with patch.object(device, "start_updater"):
            entity = SmartrentThermostat(device)
        entity.hass = Mock()
        entity.hass.async_create_task.side_effect = lambda coro, **kwargs: coro.close()
        with patch.object(client, "_async_send_command") as send:
            await entity.async_set_temperature(
                hvac_mode=HVACMode.COOL, temperature=73.8
            )
        self.assertEqual(
            [call.kwargs for call in send.await_args_list],
            [
                {"attribute_name": "mode", "value": "cool"},
                {"attribute_name": "cooling_setpoint", "value": "74"},
            ],
        )
        self.assertEqual(entity.unique_id, "7")
        self.assertEqual(entity.hvac_mode, HVACMode.HEAT)
        self.assertEqual(entity.native_target_temperature, 69)
        self.assertEqual(entity.native_target_temperature_high, 75)

    async def test_rest_mirror_is_not_a_mode_echo(self):
        from custom_components.smartrent.updates import _dispatch, watch_attribute

        apply_patches()
        client = Client("user", "pass", Mock())
        device = Thermostat(7, client)
        client._subscribed_devices.add(device)
        device._mode = "heat"
        read = watch_attribute(device, "mode")
        with patch.object(
            client,
            "async_get_device_data",
            return_value={"attributes": [{"name": "mode", "state": "cool"}]},
        ):
            await device._async_fetch_state()
        self.assertIsNone(read())
        await _dispatch(
            client,
            '[null,null,"devices:7","update",{"type":"attr",'
            '"name":"mode","last_read_state":"cool"}]',
        )
        self.assertEqual(read(), "cool")
        self.assertIsNone(watch_attribute(device, "mode")())

    async def test_lock_missing_notification(self):
        from smartrent import DoorLock

        apply_patches()
        client = Client("user", "pass", Mock())
        device = DoorLock(8, client)
        device._locked = True
        with patch.object(
            client,
            "async_get_device_data",
            side_effect=[
                {"attributes": [{"name": "battery", "state": "80"}]},
                {"attributes": [{"name": "locked", "state": "false"}]},
            ],
        ):
            await device._async_fetch_state()
            self.assertTrue(device.get_locked())
            await device._async_fetch_state()
            self.assertFalse(device.get_locked())

    async def test_uncertain_lock_command_is_never_replayed(self):
        from smartrent import DoorLock

        from custom_components.smartrent.patches import SmartRentCommandError

        apply_patches()
        client = Client("user", "pass", Mock())
        device = DoorLock(8, client)
        device._locked = True
        with (
            patch.object(client, "_async_refresh_token"),
            patch.object(
                client, "_async_send_payload", side_effect=TimeoutError
            ) as send,
        ):
            with self.assertRaises(SmartRentCommandError):
                await device.async_set_locked(False)
        send.assert_awaited_once()
        self.assertTrue(device.get_locked())

    async def test_ha_service_can_switch_from_off_or_auto_to_cooling(self):
        from homeassistant.components.climate.services import (
            _async_service_temperature_set,
        )
        from homeassistant.const import UnitOfTemperature

        apply_patches()
        client = Client("user", "pass", Mock())
        device = Thermostat(7, client)
        with patch.object(device, "start_updater"):
            entity = SmartrentThermostat(device)
        entity.hass = Mock()
        entity.hass.config.units.temperature_unit = UnitOfTemperature.FAHRENHEIT
        entity.hass.async_create_task.side_effect = lambda coro, **kwargs: coro.close()
        call = Mock(data={"hvac_mode": "cool", "temperature": 75})
        for mode in ("off", "auto"):
            device._mode = mode
            with patch.object(client, "_async_send_command") as send:
                await _async_service_temperature_set(entity, call)
                self.assertEqual(
                    [x.kwargs["value"] for x in send.await_args_list], ["cool", "75"]
                )
                self.assertEqual(device.get_mode(), mode)
