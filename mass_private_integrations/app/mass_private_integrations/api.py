"""REST API consumed by the add-on frontend."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from .models import (
    ConnectionTestRequest,
    InstallRequest,
    SettingsUpdate,
    SourceRequest,
    SyncRequest,
)
from .service import ManagerService

router = APIRouter(prefix="/api")


def _service(request: Request) -> ManagerService:
    return request.app.state.service


def _actor(request: Request) -> str | None:
    return getattr(request.state, "actor", None)


@router.get("/status")
async def get_status(request: Request) -> dict[str, Any]:
    return await _service(request).status()


@router.get("/providers")
async def list_providers(request: Request) -> list[dict[str, Any]]:
    return [view.model_dump(mode="json") for view in _service(request)._provider_views()]


@router.post("/providers/inspect")
async def inspect_source(request: Request, payload: SourceRequest) -> dict[str, Any]:
    result = await _service(request).inspect_source(payload)
    return result.model_dump(mode="json")


@router.post("/providers/install")
async def install_provider(request: Request, payload: InstallRequest) -> dict[str, Any]:
    return await _service(request).install(payload, _actor(request))


@router.post("/providers/check-updates")
async def check_all_updates(request: Request, apply: bool = Query(default=False)) -> dict[str, Any]:
    results = await _service(request).check_all_updates(_actor(request), apply=apply)
    return {"results": [result.model_dump(mode="json") for result in results]}


@router.get("/providers/{domain}")
async def get_provider(request: Request, domain: str) -> dict[str, Any]:
    return _service(request).provider_view(domain).model_dump(mode="json")


@router.post("/providers/{domain}/check-update")
async def check_update(
    request: Request,
    domain: str,
    apply: bool = Query(default=False),
    force: bool = Query(default=False),
) -> dict[str, Any]:
    result = await _service(request).check_update(domain, _actor(request), apply=apply, force=force)
    return result.model_dump(mode="json")


@router.post("/providers/{domain}/update")
async def update_provider(
    request: Request, domain: str, force: bool = Query(default=False)
) -> dict[str, Any]:
    return await _service(request).update_provider(domain, _actor(request), force=force)


@router.post("/providers/{domain}/remove")
async def remove_provider(request: Request, domain: str) -> dict[str, Any]:
    return await _service(request).remove(domain, _actor(request))


@router.post("/sync")
async def sync(request: Request, payload: SyncRequest) -> dict[str, Any]:
    result = await _service(request).sync(force=payload.force, actor=_actor(request))
    return result.model_dump(mode="json")


@router.get("/github/repositories")
async def list_repositories(
    request: Request, query: str = Query(default="", max_length=100)
) -> list[dict[str, Any]]:
    repos = await _service(request).list_repositories(query)
    return [repo.model_dump(mode="json") for repo in repos]


@router.get("/activity")
async def get_activity(
    request: Request, limit: int = Query(default=100, ge=1, le=250)
) -> list[dict[str, Any]]:
    return [entry.model_dump(mode="json") for entry in _service(request).get_activity(limit)]


@router.get("/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    return _service(request).get_settings().model_dump(mode="json")


@router.put("/settings")
async def update_settings(request: Request, payload: SettingsUpdate) -> dict[str, Any]:
    result = await _service(request).update_settings(payload, _actor(request))
    return result.model_dump(mode="json")


@router.post("/settings/test/github")
async def test_github(request: Request, payload: ConnectionTestRequest) -> dict[str, Any]:
    return await _service(request).test_github(payload)


@router.post("/settings/test/ma")
async def test_ma(request: Request, payload: ConnectionTestRequest) -> dict[str, Any]:
    return await _service(request).test_ma(payload)


@router.post("/settings/test/docker")
async def test_docker(request: Request) -> dict[str, Any]:
    runtime = await _service(request).refresh_environment()
    return {
        "available": runtime.docker_available,
        "error": runtime.docker_error,
        "container": runtime.container.name if runtime.container else None,
        "running": runtime.container.running if runtime.container else False,
    }
