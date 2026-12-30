"""Minimal Music Assistant HTTP JSON-RPC client used for health and playback checks."""

from __future__ import annotations

from typing import Any

import httpx

from .errors import MusicAssistantError


class MusicAssistantClient:
    """Calls Music Assistant's JSON-RPC endpoint at ``<url>/api``."""

    def __init__(
        self,
        url: str,
        token: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.url = url.rstrip("/")
        self.token = token
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers={"Accept": "application/json"},
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def call(self, command: str, args: dict[str, Any] | None = None) -> Any:
        if not self.url or not self.token:
            raise MusicAssistantError("Music Assistant URL and token are not configured.")
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            response = await self._client.post(
                f"{self.url}/api",
                headers=headers,
                json={
                    "message_id": "mass-private-integrations",
                    "command": command,
                    "args": args or {},
                },
            )
        except httpx.HTTPError as err:
            raise MusicAssistantError(f"Could not reach Music Assistant: {err}") from err
        if response.status_code in (401, 403):
            raise MusicAssistantError(
                "Music Assistant rejected the token or it lacks administrator permissions."
            )
        try:
            payload = response.json()
        except ValueError as err:
            raise MusicAssistantError(
                f"Music Assistant returned a non-JSON answer (HTTP {response.status_code})."
            ) from err
        if response.status_code >= 400:
            detail = ""
            if isinstance(payload, dict):
                detail = str(
                    payload.get("details")
                    or payload.get("message")
                    or payload.get("error_code")
                    or ""
                )
            raise MusicAssistantError(
                detail or f"Music Assistant answered HTTP {response.status_code}."
            )
        return payload

    async def get_info(self) -> dict[str, Any]:
        payload = await self.call("info")
        if not isinstance(payload, dict):
            raise MusicAssistantError("Music Assistant returned an unexpected info response.")
        return payload

    async def get_manifests(self) -> list[dict[str, Any]]:
        payload = await self.call("providers/manifests")
        if not isinstance(payload, list):
            raise MusicAssistantError("Music Assistant returned an unexpected provider list.")
        return [item for item in payload if isinstance(item, dict)]

    async def is_playing(self) -> bool:
        """Return True when any Music Assistant queue reports active playback."""
        payload = await self.call("player_queues/all")
        if not isinstance(payload, list):
            return False
        for queue in payload:
            if isinstance(queue, dict) and str(queue.get("state", "")).lower() == "playing":
                return True
        return False
