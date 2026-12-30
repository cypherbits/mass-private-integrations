"""Music Assistant JSON-RPC client."""

from __future__ import annotations

import json

import httpx
import pytest

from mass_private_integrations.errors import MusicAssistantAuthError, MusicAssistantError
from mass_private_integrations.ma_client import MusicAssistantClient


def make_client(handler) -> MusicAssistantClient:
    return MusicAssistantClient(
        "http://ma.local:8095/", "ma-token", transport=httpx.MockTransport(handler)
    )


async def test_call_uses_json_rpc_shape_and_bearer_token() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"server_version": "2.11.3", "name": "Home"})

    client = make_client(handler)
    info = await client.get_info()
    assert info["server_version"] == "2.11.3"
    assert seen["url"] == "http://ma.local:8095/api"
    assert seen["auth"] == "Bearer ma-token"
    assert seen["body"] == {
        "message_id": "mass-private-integrations",
        "command": "info",
        "args": {},
    }
    await client.aclose()


async def test_call_returns_command_errors_with_detail() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error_code": "InvalidCommand",
                "details": "Invalid Command: providers/manifests",
            },
        )

    client = make_client(handler)
    with pytest.raises(MusicAssistantError, match="Invalid Command"):
        await client.get_manifests()
    await client.aclose()


async def test_auth_failure_is_explained() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error_code": "AuthenticationRequired"})

    client = make_client(handler)
    with pytest.raises(MusicAssistantAuthError, match="rejected the token"):
        await client.get_manifests()
    await client.aclose()


async def test_verify_admin_requires_authenticated_endpoints() -> None:
    commands: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        command = json.loads(request.content)["command"]
        commands.append(command)
        assert request.headers["authorization"] == "Bearer ma-token"
        if command == "providers/manifests":
            return httpx.Response(200, json=[{"domain": "spotify"}])
        if command == "player_queues/all":
            return httpx.Response(200, json=[])
        raise AssertionError(command)

    client = make_client(handler)
    manifests = await client.verify_admin()
    assert [item["domain"] for item in manifests] == ["spotify"]
    assert commands == ["providers/manifests", "player_queues/all"]
    await client.aclose()


async def test_get_provider_configs_asks_for_unavailable_instances() -> None:
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            json=[{"domain": "demo", "instance_id": "demo_1", "status": "loaded"}],
        )

    client = make_client(handler)
    configs = await client.get_provider_configs()
    assert configs[0]["status"] == "loaded"
    assert seen["command"] == "config/providers"
    assert seen["args"]["include_unavailable"] is True
    await client.aclose()


async def test_is_playing_reads_queue_states() -> None:
    state = {"playing": False}

    def handler(request: httpx.Request) -> httpx.Response:
        assert json.loads(request.content)["command"] == "player_queues/all"
        queues = [{"queue_id": "a", "state": "idle"}]
        if state["playing"]:
            queues.append({"queue_id": "b", "state": "playing"})
        return httpx.Response(200, json=queues)

    client = make_client(handler)
    assert await client.is_playing() is False
    state["playing"] = True
    assert await client.is_playing() is True
    await client.aclose()
