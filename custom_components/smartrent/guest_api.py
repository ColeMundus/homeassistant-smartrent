"""Guest endpoints from alex4108/smartrent-py at 3ad52c5 for the pinned client."""

import asyncio

from smartrent.utils import SMARTRENT_BASE_URI, SMARTRENT_HUBS_URI, Client

from .access_manager import AccessOperationError
from .discovery import async_get

_CODE_URL = "https://control.smartrent.com/api/v1/hubs/{}/devices/{}/codes/{}"


class GuestAPI:
    """Send only policy-validated requests from SmartRentAccessManager."""

    def __init__(self, client: Client) -> None:
        self._client = client

    async def async_get_hubs(self) -> list[dict]:
        data = await async_get(self._client, SMARTRENT_HUBS_URI)
        return data if isinstance(data, list) else data["records"]

    async def async_get_unit_access(self, unit_id: int) -> dict:
        data = await async_get(
            self._client, f"{SMARTRENT_BASE_URI}units/{unit_id}/access"
        )
        if (
            not isinstance(data, dict)
            or data.get("errors")
            or not isinstance(data.get("guests", data.get("guest_access_codes")), list)
        ):
            raise AccessOperationError("Incomplete SmartRent access response")
        return data

    async def _write(self, method: str, url: str, fields: dict | None = None) -> dict:
        """Never automatically replay a credential mutation, even on timeout."""
        client = self._client
        body = {k: v for k, v in (fields or {}).items() if v is not None}
        async with asyncio.timeout(15):
            await client._async_refresh_token()
            async with client._aiohttp_session.request(
                method,
                url,
                json=body or None,
                allow_redirects=False,
                headers={"authorization": f"Bearer {client._token}"},
            ) as response:
                if not 200 <= response.status < 300:
                    raise AccessOperationError("SmartRent rejected the guest request")
                if response.status == 204 or method == "DELETE":
                    return {}
                result = await response.json(content_type=None)
                if not isinstance(result, dict) or result.get("errors"):
                    raise AccessOperationError("Invalid SmartRent guest response")
                return result

    async def async_create_guest_access_code(self, unit_id: int, **fields) -> dict:
        url = f"{SMARTRENT_BASE_URI}units/{unit_id}/resident-guest-access-codes"
        return await self._write("POST", url, fields)

    async def async_update_guest_access_code(
        self, hub_id: int, device_id: int, code_id: int, **fields
    ) -> dict:
        return await self._write(
            "PATCH", _CODE_URL.format(hub_id, device_id, code_id), fields
        )

    async def async_delete_guest_access_code(
        self, hub_id: int, device_id: int, code_id: int
    ) -> None:
        await self._write("DELETE", _CODE_URL.format(hub_id, device_id, code_id))
