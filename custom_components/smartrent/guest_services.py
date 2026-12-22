"""Register response-only guest actions on SmartRent locks."""

import inspect
import logging
from collections.abc import Awaitable, Callable

from homeassistant.components.lock import DOMAIN as LOCK_DOMAIN
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import service

from .access_manager import (
    ACTIVATION_TYPES,
    AccessOperationError,
    AccessValidationError,
    SmartRentAccessManager,
)
from .const import (
    DOMAIN,
    SERVICE_CREATE_GUEST_CODE,
    SERVICE_DELETE_GUEST_CODE,
    SERVICE_GET_GUEST_CODES,
    SERVICE_UPDATE_GUEST_CODE,
)
from .guest_api import GuestAPI

try:
    import probatio as vol
except ImportError:
    import voluptuous as vol


def _code_id(value) -> int:
    if type(value) is int and value > 0:
        return value
    if isinstance(value, str) and value.isdecimal() and int(value) > 0:
        return int(value)
    raise vol.Invalid("Expected a positive code ID")


async def _handle(entity, call: ServiceCall) -> dict:
    """Reject broad targets before making any request for guest credentials."""
    if not call.context.user_id:
        raise ServiceValidationError("Guest actions require an administrator session")
    targets = call.data.get("entity_id")
    if targets not in (entity.entity_id, [entity.entity_id]) or any(
        field in call.data for field in set(cv.ENTITY_SERVICE_FIELDS) - {"entity_id"}
    ):
        raise ServiceValidationError("Select one SmartRent lock by entity ID")
    manager = SmartRentAccessManager(
        GuestAPI(entity.device._client), entity.device._device_id
    )
    actions: dict[str, Callable[..., Awaitable[dict]]] = {
        SERVICE_GET_GUEST_CODES: manager.async_get_guest_codes,
        SERVICE_CREATE_GUEST_CODE: manager.async_create_guest_code,
        SERVICE_UPDATE_GUEST_CODE: manager.async_update_guest_code,
        SERVICE_DELETE_GUEST_CODE: manager.async_delete_guest_code,
    }
    try:
        return await actions[call.service](**service.remove_entity_service_fields(call))
    except AccessValidationError as exc:
        raise ServiceValidationError(str(exc)) from None
    except AccessOperationError as exc:
        raise HomeAssistantError(str(exc)) from None


def register_guest_services(hass: HomeAssistant) -> None:
    """Keep guest services disabled when HA cannot enforce admin permissions."""
    register = getattr(service, "async_register_platform_entity_service", None)
    if register is None or "admin_only" not in inspect.signature(register).parameters:
        logging.getLogger(__name__).warning(
            "Guest actions require HA admin-only services"
        )
        return

    fields = {
        "activation_type": vol.In(ACTIVATION_TYPES),
        "first_name": cv.string,
        "last_name": cv.string,
        "phone": cv.string,
        "email": cv.string,
        "start_at": cv.string,
        "end_at": cv.string,
        "recurring_start_time": cv.string,
        "recurring_end_time": cv.string,
        "recurring_days": vol.All(cv.ensure_list, [cv.string]),
    }
    required = {"activation_type", "first_name", "last_name"}
    code_id = {vol.Required("code_id"): _code_id}
    schemas = {
        SERVICE_GET_GUEST_CODES: None,
        SERVICE_CREATE_GUEST_CODE: {
            (vol.Required if key in required else vol.Optional)(key): validator
            for key, validator in fields.items()
        },
        SERVICE_UPDATE_GUEST_CODE: {
            **code_id,
            **{vol.Optional(k): v for k, v in fields.items()},
        },
        SERVICE_DELETE_GUEST_CODE: code_id,
    }
    for name, schema in schemas.items():
        register(
            hass,
            DOMAIN,
            name,
            entity_domain=LOCK_DOMAIN,
            admin_only=True,
            schema=schema,
            func=_handle,
            supports_response=SupportsResponse.ONLY,
        )
