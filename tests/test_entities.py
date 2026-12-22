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
