"""FastAPI application, static frontend hosting and background loops."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .api import router
from .archive import ArchiveError
from .docker_api import DockerAdapter, DockerClient
from .errors import AppError, DockerError, GitHubError, MusicAssistantError
from .github import GitHubClient
from .packages import PackageStore
from .service import ManagerService
from .store import Store

_LOGGER = logging.getLogger(__name__)


async def _reconcile_loop(service: ManagerService) -> None:
    """Keep the container in sync with the desired provider set."""
    await asyncio.sleep(1.0)
    while True:
        try:
            await service.auto_reconcile()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a background loop must survive
            _LOGGER.exception("Periodic reconciliation failed")
        await asyncio.sleep(service.settings.reconcile_interval_seconds)


async def _update_loop(service: ManagerService) -> None:
    """Check GitHub for provider updates when automatic checks are enabled."""
    import time

    last_check: float | None = None
    while True:
        try:
            settings = service.settings
            interval = settings.auto_check_interval_hours * 3600
            now = time.monotonic()
            if settings.auto_check_updates and (last_check is None or now - last_check >= interval):
                last_check = now
                await service.check_all_updates("auto-update", apply=settings.auto_apply_updates)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Automatic update check failed")
        await asyncio.sleep(30.0)


def create_app(
    service: ManagerService | None = None,
    *,
    static_dir: Path | None = None,
    require_ingress: bool | None = None,
    start_background: bool = True,
) -> FastAPI:
    """Build the FastAPI app. Tests can inject a service and disable background tasks."""
    if service is None:
        data_dir = Path(os.environ.get("MASS_DATA_DIR", "/data"))
        store = Store(data_dir)
        github = GitHubClient()
        docker = DockerAdapter(
            DockerClient(os.environ.get("MASS_DOCKER_SOCKET", "/var/run/docker.sock"))
        )
        service = ManagerService(store, PackageStore(store.packages_dir), github, docker)
    if static_dir is None:
        env_static = os.environ.get("MASS_STATIC_DIR")
        static_dir = Path(env_static) if env_static else None
    if require_ingress is None:
        require_ingress = os.environ.get("MASS_REQUIRE_INGRESS", "false").lower() in (
            "1",
            "true",
            "yes",
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        tasks: list[asyncio.Task[None]] = []
        if require_ingress and (static_dir is None or not (static_dir / "index.html").is_file()):
            # Add-on mode must not come up with a broken web interface. Failing
            # at startup makes this visible in the Supervisor log and in CI.
            raise RuntimeError(
                "Frontend assets are missing (expected index.html in "
                f"{static_dir or 'an unset static directory'}). "
                "Check MASS_STATIC_DIR and the add-on image."
            )
        try:
            await service.refresh_environment()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Initial environment refresh failed")
        if start_background:
            tasks.append(asyncio.create_task(_reconcile_loop(service)))
            tasks.append(asyncio.create_task(_update_loop(service)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
            with contextlib.suppress(Exception):
                await service.github.aclose()
            with contextlib.suppress(Exception):
                await service.docker.client.aclose()

    app = FastAPI(title="MASS Private Integrations", version="0.1.0", lifespan=lifespan)
    app.state.service = service
    app.state.static_dir = static_dir
    app.state.require_ingress = require_ingress

    @app.middleware("http")
    async def ingress_guard_and_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
        headers = request.headers
        actor = (
            headers.get("x-remote-user-display-name")
            or headers.get("x-remote-user-name")
            or headers.get("x-remote-user-id")
            or "local"
        )
        request.state.actor = actor
        if (
            request.url.path.startswith("/api")
            and require_ingress
            and not headers.get("x-remote-user-id")
        ):
            return JSONResponse(
                status_code=403,
                content={"detail": "This API is only available through Home Assistant Ingress."},
            )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; frame-ancestors 'self'",
        )
        return response

    @app.exception_handler(AppError)
    async def app_error_handler(_: Request, err: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=err.status_code, content={"detail": err.message, "code": err.code}
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_: Request, err: RequestValidationError) -> JSONResponse:
        errors = err.errors()
        first = errors[0] if errors else {}
        location = ".".join(
            str(part) for part in first.get("loc", ()) if part not in ("body", "query", "path")
        )
        message = str(first.get("msg") or "Invalid request.")
        detail = f"{location}: {message}" if location else message
        return JSONResponse(status_code=422, content={"detail": detail, "code": "validation_error"})

    @app.exception_handler(GitHubError)
    async def github_error_handler(_: Request, err: GitHubError) -> JSONResponse:
        return JSONResponse(status_code=502, content={"detail": str(err), "code": "github_error"})

    @app.exception_handler(ArchiveError)
    async def archive_error_handler(_: Request, err: ArchiveError) -> JSONResponse:
        return JSONResponse(
            status_code=422, content={"detail": str(err), "code": "invalid_provider"}
        )

    @app.exception_handler(DockerError)
    async def docker_error_handler(_: Request, err: DockerError) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(err), "code": "docker_error"})

    @app.exception_handler(MusicAssistantError)
    async def ma_error_handler(_: Request, err: MusicAssistantError) -> JSONResponse:
        return JSONResponse(
            status_code=502, content={"detail": str(err), "code": "music_assistant_error"}
        )

    app.include_router(router)

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/{full_path:path}", include_in_schema=False)
    async def frontend(full_path: str):  # type: ignore[no-untyped-def]
        directory: Path | None = app.state.static_dir
        if directory is None or not (directory / "index.html").is_file():
            return HTMLResponse(
                "<h1>MASS Private Integrations</h1>"
                "<p>The frontend has not been built. Run <code>npm run build</code> in the "
                "frontend folder or build the add-on image.</p>",
                status_code=200,
            )
        candidate = await asyncio.to_thread(_static_candidate, directory, full_path)
        if candidate is not None:
            return FileResponse(candidate)
        return FileResponse(directory / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def _static_candidate(directory: Path, full_path: str) -> Path | None:
    """Return an existing static file inside the built frontend, never outside it."""
    if not full_path:
        return None
    root = directory.resolve()
    candidate = (directory / full_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None
