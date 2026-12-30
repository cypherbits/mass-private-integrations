"""Application service: provider lifecycle, reconciliation, health and rollback."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import Any

from . import __version__
from .archive import ProviderPackage, extract_providers
from .docker_api import ContainerInfo, DockerAdapter, WorkspaceInfo
from .errors import (
    AppError,
    ArchiveError,
    ConflictError,
    DockerError,
    GitHubError,
    MusicAssistantAuthError,
    MusicAssistantError,
    NotFoundError,
    UnmanagedProviderError,
)
from .github import GitHubClient
from .ma_client import MusicAssistantClient
from .models import (
    ActivityEntry,
    ConnectionTestRequest,
    GitHubRepoInfo,
    InspectResponse,
    InstallRequest,
    ProviderCandidateInfo,
    ProviderRecord,
    ProviderView,
    Secrets,
    Settings,
    SettingsUpdate,
    SettingsView,
    SourceInfo,
    SourceRequest,
    State,
    SyncResult,
    UpdateCheckResult,
    UpdateInfo,
    utcnow,
)
from .packages import PackageStore
from .store import Store

_LOGGER = logging.getLogger(__name__)

PROTECTED_DOMAINS = frozenset({"community_catalog", "hass", "homeassistant", "providers"})


@dataclass
class Runtime:
    """Volatile observations; never persisted."""

    docker_available: bool = False
    docker_error: str | None = None
    container: ContainerInfo | None = None
    workspace: WorkspaceInfo | None = None
    ma_configured: bool = False
    ma_reachable: bool = False
    # True once the saved URL and token have passed an authenticated admin check.
    # It survives a temporary outage (and add-on restarts through the stored
    # fingerprint) so verified mode does not silently degrade to basic mode.
    ma_verified: bool = False
    ma_auth_error: bool = False
    ma_error: str | None = None
    ma_info: dict[str, Any] = field(default_factory=dict)
    playing: bool = False
    last_reconcile_at: Any = None
    last_result: SyncResult | None = None


class ManagerService:
    """Coordinates GitHub, the package store and the Music Assistant container."""

    def __init__(
        self,
        store: Store,
        packages: PackageStore,
        github: GitHubClient,
        docker: DockerAdapter,
        *,
        ma_factory: type[MusicAssistantClient] = MusicAssistantClient,
    ) -> None:
        self.store = store
        self.packages = packages
        self.github = github
        self.docker = docker
        self.ma_factory = ma_factory
        self.settings: Settings = store.load_settings()
        self.secrets: Secrets = store.load_secrets()
        self.state: State = store.load_state()
        self.runtime = Runtime()
        fingerprint = self._ma_fingerprint()
        self.runtime.ma_verified = bool(
            fingerprint and self.settings.ma_verified_fingerprint == fingerprint
        )
        self.github.set_token(self.secrets.github_token or None)
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ helpers

    def _save_state(self) -> None:
        self.store.save_state(self.state)

    def _log(
        self,
        action: str,
        message: str,
        *,
        target: str | None = None,
        status: str = "info",
        actor: str | None = None,
    ) -> None:
        try:
            self.store.append_activity(
                Store.new_activity(action, message, target=target, status=status, actor=actor)
            )
        except OSError:
            _LOGGER.exception("Could not write the activity log")

    def _ma_client(self) -> MusicAssistantClient | None:
        if not self.settings.ma_url or not self.secrets.ma_token:
            return None
        return self.ma_factory(self.settings.ma_url, self.secrets.ma_token)

    def _ma_fingerprint(self) -> str:
        """Hash the URL and token pair without storing either value twice."""
        if not self.settings.ma_url or not self.secrets.ma_token:
            return ""
        raw = f"{self.settings.ma_url}\0{self.secrets.ma_token}".encode()
        return hashlib.sha256(raw).hexdigest()

    def _remember_ma_verification(self, fingerprint: str) -> None:
        self.runtime.ma_verified = True
        if self.settings.ma_verified_fingerprint != fingerprint:
            self.settings.ma_verified_fingerprint = fingerprint
            self.store.save_settings(self.settings)

    def _forget_ma_verification(self) -> None:
        self.runtime.ma_verified = False
        if self.settings.ma_verified_fingerprint:
            self.settings.ma_verified_fingerprint = ""
            self.store.save_settings(self.settings)

    def _settings_view(self) -> SettingsView:
        return SettingsView(
            **self.settings.model_dump(),
            github_token_set=bool(self.secrets.github_token),
            ma_token_set=bool(self.secrets.ma_token),
        )

    # ---------------------------------------------------------------- settings

    def get_settings(self) -> SettingsView:
        return self._settings_view()

    def get_activity(self, limit: int = 100) -> list[ActivityEntry]:
        return self.store.load_activity()[: max(1, min(limit, 250))]

    async def update_settings(self, update: SettingsUpdate, actor: str | None) -> SettingsView:
        async with self._lock:
            data = self.settings.model_dump()
            for key in (
                "ma_url",
                "ma_container",
                "auto_check_updates",
                "auto_check_interval_hours",
                "auto_apply_updates",
                "reconcile_interval_seconds",
                "health_timeout_seconds",
            ):
                value = getattr(update, key)
                if value is not None:
                    data[key] = value
            try:
                new_settings = Settings.model_validate(data)
            except Exception as err:  # noqa: BLE001 - Pydantic message is user-facing
                raise AppError(str(err)) from err

            new_secrets = self.secrets.model_copy()
            if update.clear_github_token:
                new_secrets.github_token = ""
            elif update.github_token and update.github_token.strip():
                new_secrets.github_token = update.github_token.strip()
            if update.clear_ma_token:
                new_secrets.ma_token = ""
            elif update.ma_token and update.ma_token.strip():
                new_secrets.ma_token = update.ma_token.strip()

            if (
                new_settings.ma_url != self.settings.ma_url
                or new_secrets.ma_token != self.secrets.ma_token
            ):
                # A different URL or token must prove itself again.
                new_settings.ma_verified_fingerprint = ""
                self.runtime.ma_verified = False

            self.settings = new_settings
            self.secrets = new_secrets
            self.store.save_settings(new_settings)
            self.store.save_secrets(new_secrets)
            self.github.set_token(new_secrets.github_token or None)
            self._log("settings", "Settings updated", actor=actor)
            await self.refresh_environment()
            return self._settings_view()

    async def test_github(self, request: ConnectionTestRequest) -> dict[str, Any]:
        token = (request.token or "").strip() or self.secrets.github_token
        client = GitHubClient(token or None)
        try:
            user = await client.test_credentials()
            return {"login": user.get("login"), "name": user.get("name")}
        except GitHubError as err:
            raise AppError(str(err), code="github_error") from err
        finally:
            await client.aclose()

    async def test_ma(self, request: ConnectionTestRequest) -> dict[str, Any]:
        url = (request.url or "").strip().rstrip("/") or self.settings.ma_url
        token = (request.token or "").strip() or self.secrets.ma_token
        client = MusicAssistantClient(url, token)
        try:
            info = await client.get_info()
            # info is unauthenticated in Music Assistant. Only an authenticated
            # administrator endpoint proves that the token actually works.
            manifests = await client.verify_admin()
            return {
                "server_version": info.get("server_version"),
                "name": info.get("name"),
                "homeassistant_addon": info.get("homeassistant_addon"),
                "verified": True,
                "provider_count": len(manifests),
            }
        except MusicAssistantError as err:
            raise AppError(str(err), code="music_assistant_error") from err
        finally:
            await client.aclose()

    # ------------------------------------------------------------ observations

    async def refresh_environment(self) -> Runtime:
        """Refresh Docker, workspace and Music Assistant observations."""
        runtime = self.runtime
        runtime.docker_error = None
        runtime.ma_error = None
        runtime.container = None
        runtime.workspace = None
        runtime.ma_configured = bool(self.settings.ma_url and self.secrets.ma_token)
        runtime.ma_reachable = False
        runtime.ma_auth_error = False
        runtime.playing = False
        runtime.ma_info = {}

        try:
            await self.docker.ping()
            runtime.docker_available = True
        except DockerError as err:
            runtime.docker_available = False
            runtime.docker_error = str(err)
        if runtime.docker_available:
            try:
                container = await self.docker.find_container(self.settings.ma_container)
                runtime.container = container
                if container is not None and container.running:
                    runtime.workspace = await self.docker.inspect_workspace(container)
                elif container is not None:
                    runtime.docker_error = None
            except DockerError as err:
                runtime.docker_error = str(err)
                runtime.workspace = None

        if runtime.ma_configured:
            client = self._ma_client()
            assert client is not None
            fingerprint = self._ma_fingerprint()
            # A previously verified URL + token pair stays trusted while MA is
            # briefly unreachable (for example while its container restarts).
            runtime.ma_verified = bool(
                fingerprint and self.settings.ma_verified_fingerprint == fingerprint
            )
            try:
                info = await client.get_info()
                # Reading manifests is authenticated and requires an admin scope.
                await client.get_manifests()
                runtime.ma_info = info
                runtime.ma_reachable = True
                self._remember_ma_verification(fingerprint)
                try:
                    runtime.playing = await client.is_playing()
                except MusicAssistantError as err:
                    runtime.playing = False
                    runtime.ma_error = f"Playback state unavailable: {err}"
            except MusicAssistantAuthError as err:
                runtime.ma_auth_error = True
                runtime.ma_error = str(err)
                self._forget_ma_verification()
            except MusicAssistantError as err:
                # Unreachable does not forget a valid verification; it only makes
                # this check fail. With no prior verification, basic mode applies.
                runtime.ma_error = str(err)
            finally:
                await client.aclose()
        else:
            runtime.ma_verified = False
        return runtime

    async def _manifests(self, client: MusicAssistantClient) -> list[dict[str, Any]]:
        return await client.get_manifests()

    async def _refresh_for_write(self) -> WorkspaceInfo:
        runtime = await self.refresh_environment()
        if not runtime.docker_available:
            raise AppError(
                runtime.docker_error
                or "Docker is not available. Disable Protection mode for this add-on.",
                status_code=503,
                code="docker_unavailable",
            )
        if runtime.container is None:
            raise ConflictError(
                "Music Assistant container not found. Is the Music Assistant add-on installed?"
            )
        if not runtime.container.running or runtime.workspace is None:
            raise ConflictError(
                "Music Assistant is not running. Start it before adding or changing providers."
            )
        return runtime.workspace

    # ------------------------------------------------------------- GitHub views

    def _github_client(self) -> GitHubClient:
        return self.github

    async def list_repositories(self, query: str = "") -> list[GitHubRepoInfo]:
        if not self.secrets.github_token:
            raise AppError(
                "Configure a GitHub token to browse repositories.", code="github_token_missing"
            )
        try:
            raw = await self.github.list_repositories()
        except GitHubError as err:
            raise AppError(str(err), code="github_error") from err
        query = query.strip().lower()
        result: list[GitHubRepoInfo] = []
        for repo in raw:
            full_name = str(repo.get("full_name") or "")
            if (
                query
                and query not in full_name.lower()
                and query not in str(repo.get("description") or "").lower()
            ):
                continue
            result.append(
                GitHubRepoInfo(
                    full_name=full_name,
                    description=repo.get("description"),
                    private=bool(repo.get("private")),
                    archived=bool(repo.get("archived")),
                    fork=bool(repo.get("fork")),
                    default_branch=repo.get("default_branch"),
                    updated_at=repo.get("updated_at"),
                )
            )
        return result

    async def _resolve_and_extract(
        self, repository: str, ref_type: str, ref: str | None
    ) -> tuple[SourceInfo, list[ProviderPackage]]:
        try:
            source = await self.github.resolve_source(repository, ref_type, ref)  # type: ignore[arg-type]
            archive = await self.github.download_tarball(source.repository, source.commit_sha)
        except GitHubError as err:
            raise AppError(str(err), code="github_error") from err
        except ValueError as err:
            raise AppError(str(err)) from err
        try:
            packages = extract_providers(archive)
        except ArchiveError as err:
            raise AppError(str(err), status_code=422, code="invalid_provider") from err
        return source, packages

    @staticmethod
    def _candidate_info(package: ProviderPackage) -> ProviderCandidateInfo:
        return ProviderCandidateInfo(
            domain=package.domain,
            name=package.name,
            description=package.description,
            provider_type=package.provider_type,
            manifest_version=package.manifest_version,
            requirements=list(package.requirements),
            package_hash=package.package_hash,
        )

    async def inspect_source(self, request: SourceRequest) -> InspectResponse:
        source, packages = await self._resolve_and_extract(
            request.repository, request.ref_type, request.ref
        )
        return InspectResponse(
            source=source, providers=[self._candidate_info(package) for package in packages]
        )

    # ------------------------------------------------------------- provider views

    def _provider_status(self, record: ProviderRecord, workspace: WorkspaceInfo | None) -> str:
        actual = workspace.managed.get(record.domain) if workspace else None
        if record.removing:
            return "removing"
        if record.applied_hash is None:
            if record.failed_hash and record.target_hash is None:
                return "failed"
            return "pending"
        if record.failed_hash and record.failed_hash == record.applied_hash:
            return "quarantined"
        if record.target_hash != record.applied_hash:
            return "pending"
        if record.last_error or record.failed_hash:
            return "attention"
        if workspace is not None:
            if record.domain in workspace.existing:
                return "attention"
            if actual != record.applied_hash:
                return "pending"
        elif record.last_error:
            return "attention"
        return "installed"

    def _provider_views(self) -> list[ProviderView]:
        workspace = self.runtime.workspace
        views: list[ProviderView] = []
        for record in sorted(self.state.providers.values(), key=lambda item: item.domain):
            status = self._provider_status(record, workspace)
            actual = workspace.managed.get(record.domain) if workspace else None
            views.append(
                ProviderView(
                    **record.model_dump(),
                    status=status,  # type: ignore[arg-type]
                    actual_hash=actual,
                )
            )
        return views

    def _get_record(self, domain: str) -> ProviderRecord:
        record = self.state.providers.get(domain)
        if record is None:
            raise NotFoundError(f"Provider {domain!r} is not managed by this add-on.")
        return record

    @staticmethod
    def _apply_package_metadata(record: ProviderRecord, package: ProviderPackage) -> None:
        """Keep the displayed manifest metadata in step with the target version."""
        record.name = package.name
        record.description = package.description
        record.provider_type = package.provider_type
        record.manifest_version = package.manifest_version
        record.requirements = list(package.requirements)

    def provider_view(self, domain: str) -> ProviderView:
        record = self._get_record(domain)
        view = ProviderView(
            **record.model_dump(),
            status=self._provider_status(record, self.runtime.workspace),  # type: ignore[arg-type]
            actual_hash=self.runtime.workspace.managed.get(domain)
            if self.runtime.workspace
            else None,
        )
        return view

    def _desired_hashes(self, records: dict[str, ProviderRecord] | None = None) -> dict[str, str]:
        source = records if records is not None else self.state.providers
        return {
            domain: record.target_hash
            for domain, record in source.items()
            if record.target_hash and not record.removing
        }

    def _pending_summary(self) -> tuple[list[str], list[str]]:
        workspace = self.runtime.workspace
        desired = self._desired_hashes()
        pending: list[str] = []
        removals: list[str] = []
        if workspace is not None:
            for domain, package_hash in desired.items():
                if workspace.managed.get(domain) != package_hash:
                    pending.append(domain)
            removals = sorted(domain for domain in workspace.managed if domain not in desired)
        else:
            for domain, record in self.state.providers.items():
                if record.removing:
                    if record.applied_hash:
                        removals.append(domain)
                elif record.target_hash and record.target_hash != record.applied_hash:
                    pending.append(domain)
        return sorted(pending), removals

    async def status(self) -> dict[str, Any]:
        """Return a snapshot for the dashboard."""
        runtime = self.runtime
        pending, removals = self._pending_summary()
        views = self._provider_views()
        container = runtime.container
        return {
            "version": __version__,
            "docker": {
                "available": runtime.docker_available,
                "error": runtime.docker_error,
            },
            "container": {
                "id": container.id[:12] if container else None,
                "name": container.name if container else None,
                "image": container.image if container else None,
                "running": container.running if container else False,
                "status": container.status if container else None,
                "python_executable": runtime.workspace.python_executable
                if runtime.workspace
                else None,
                "providers_dir": runtime.workspace.providers_dir if runtime.workspace else None,
            },
            "music_assistant": {
                "configured": runtime.ma_configured,
                "reachable": runtime.ma_reachable,
                "verified": runtime.ma_verified,
                "auth_error": runtime.ma_auth_error,
                "mode": (
                    "disabled"
                    if not runtime.ma_configured
                    else "verified"
                    if runtime.ma_verified
                    else "auth_error"
                    if runtime.ma_auth_error
                    else "unverified"
                ),
                "error": runtime.ma_error,
                "url": self.settings.ma_url,
                "playing": runtime.playing,
                "server_version": runtime.ma_info.get("server_version"),
                "name": runtime.ma_info.get("name"),
            },
            "providers": {
                "managed": len(views),
                "installed": sum(1 for view in views if view.status == "installed"),
                "updates": sum(1 for view in views if view.update is not None),
                "attention": sum(
                    1 for view in views if view.status in ("failed", "quarantined", "attention")
                ),
            },
            "pending": {"providers": pending, "removals": removals},
            "pending_changes": bool(pending or removals),
            "reconcile": {
                "at": runtime.last_reconcile_at,
                "result": runtime.last_result.model_dump(mode="json")
                if runtime.last_result
                else None,
            },
            "settings": {
                "auto_check_updates": self.settings.auto_check_updates,
                "auto_apply_updates": self.settings.auto_apply_updates,
            },
        }

    # ----------------------------------------------------------------- install

    async def _assert_installable(
        self, domain: str, workspace: WorkspaceInfo, *, override: bool = False
    ) -> None:
        if domain in PROTECTED_DOMAINS:
            raise ConflictError(f"The domain {domain!r} is reserved.")
        existing = self.state.providers.get(domain)
        if existing is not None and not (
            existing.target_hash is None and existing.applied_hash is None and not existing.removing
        ):
            raise ConflictError(
                f"The provider {domain!r} is already managed by this add-on. Use Update instead."
            )
        if domain in workspace.existing and not override:
            raise ConflictError(
                f"A provider folder named {domain!r} already exists in Music Assistant and was "
                "not installed by this add-on. Enable the override option to replace it.",
                code="folder_exists",
            )
        if self.runtime.ma_verified and not self.runtime.ma_reachable:
            raise ConflictError(
                "Verified mode could not reach the Music Assistant API to check for provider "
                "collisions. Try again when the API is reachable, or clear the API token to "
                "use basic mode."
            )
        if self.runtime.ma_reachable:
            client = self._ma_client()
            if client is not None:
                try:
                    manifests = await self._manifests(client)
                except MusicAssistantError:
                    manifests = []
                finally:
                    await client.aclose()
                domains = {str(item.get("domain")) for item in manifests}
                if (
                    domain in domains
                    and domain not in workspace.managed
                    and domain not in workspace.existing
                ):
                    raise ConflictError(
                        f"A provider with domain {domain!r} is already installed in Music "
                        "Assistant (for example from the community catalog). Remove it there "
                        "or use another source."
                    )

    async def install(self, request: InstallRequest, actor: str | None) -> dict[str, Any]:
        async with self._lock:
            workspace = await self._refresh_for_write()
            source, packages = await self._resolve_and_extract(
                request.repository, request.ref_type, request.ref
            )
            package = next((item for item in packages if item.domain == request.domain), None)
            if package is None:
                available = ", ".join(item.domain for item in packages) or "none"
                raise NotFoundError(
                    f"The repository does not contain provider {request.domain!r} "
                    f"(found: {available})."
                )
            overriding = bool(request.override and package.domain in workspace.existing)
            await self._assert_installable(package.domain, workspace, override=request.override)
            self.packages.save(package)
            now = utcnow()
            record = ProviderRecord(
                domain=package.domain,
                name=package.name,
                description=package.description,
                provider_type=package.provider_type,
                manifest_version=package.manifest_version,
                requirements=list(package.requirements),
                source=source,
                target_hash=package.package_hash,
                override_unmanaged=overriding,
                updated_at=now,
            )
            self.state.providers[package.domain] = record
            self._save_state()
            self._log(
                "install",
                f"Installing {package.name} ({package.domain}) from {source.repository} "
                f"at {source.version_label}.",
                target=package.domain,
                actor=actor,
            )
            result = await self._reconcile_locked(force=False, reason="install", actor=actor)
            if result.action == "error" and result.code == "folder_exists":
                raise ConflictError(
                    f"A provider folder named {package.domain!r} already exists in Music "
                    "Assistant and was not installed by this add-on. Enable the override "
                    "option to replace it.",
                    code="folder_exists",
                )
            provider = (
                self.provider_view(package.domain)
                if package.domain in self.state.providers
                else None
            )
            return {"provider": provider, "sync": result}

    # ------------------------------------------------------------ update checks

    async def _resolve_update_locked(
        self, record: ProviderRecord, *, force: bool = False
    ) -> tuple[SourceInfo | None, ProviderPackage | None, str]:
        if record.removing:
            return None, None, "The provider is being removed."
        if record.source.ref_type in ("tag", "commit"):
            return None, None, "This provider is pinned to a fixed tag or commit."
        source, packages = await self._resolve_and_extract(
            record.source.repository, record.source.ref_type, record.source.ref
        )
        if source.commit_sha == record.source.commit_sha:
            return None, None, "Already at the newest commit for this ref."
        package = next((item for item in packages if item.domain == record.domain), None)
        if package is None:
            raise AppError(
                f"The latest source for {record.source.repository} no longer contains "
                f"provider {record.domain!r}.",
                status_code=422,
                code="invalid_provider",
            )
        if package.package_hash in (record.applied_hash, record.target_hash):
            return None, None, "The provider content has not changed."
        if not force and package.package_hash == record.failed_hash:
            return (
                None,
                None,
                "The newest version failed before and is quarantined. Use force to retry.",
            )
        return source, package, f"{source.version_label} is available."

    async def check_update(
        self, domain: str, actor: str | None, *, apply: bool = False, force: bool = False
    ) -> UpdateCheckResult:
        async with self._lock:
            record = self._get_record(domain)
            source, package, message = await self._resolve_update_locked(record, force=force)
            if package is None or source is None:
                changed = record.update is not None
                record.update = None
                if changed:
                    self._save_state()
                return UpdateCheckResult(domain=domain, update_available=False, message=message)
            if apply:
                self.packages.save(package)
                self._apply_package_metadata(record, package)
                record.source = source
                record.target_hash = package.package_hash
                record.update = None
                record.last_error = None
                record.updated_at = utcnow()
                self._save_state()
                self._log(
                    "update",
                    f"Updating {record.name} ({domain}) to {source.version_label}.",
                    target=domain,
                    actor=actor,
                )
                await self._reconcile_locked(force=False, reason="update", actor=actor)
                return UpdateCheckResult(domain=domain, update_available=True, message=message)
            record.update = UpdateInfo(source=source, package_hash=package.package_hash)
            record.updated_at = utcnow()
            self._save_state()
            return UpdateCheckResult(domain=domain, update_available=True, message=message)

    async def update_provider(
        self, domain: str, actor: str | None, *, force: bool = False
    ) -> dict[str, Any]:
        async with self._lock:
            record = self._get_record(domain)
            if record.removing:
                raise ConflictError("The provider is being removed.")
            source, package, message = await self._resolve_update_locked(record, force=force)
            if package is None or source is None:
                # A manual update may simply re-apply a pending target.
                result = await self._reconcile_locked(force=False, reason="apply", actor=actor)
                return {"provider": self.provider_view(domain), "sync": result, "message": message}
            self.packages.save(package)
            self._apply_package_metadata(record, package)
            record.source = source
            record.target_hash = package.package_hash
            record.update = None
            record.last_error = None
            record.updated_at = utcnow()
            self._save_state()
            self._log(
                "update",
                f"Updating {record.name} ({domain}) to {source.version_label}.",
                target=domain,
                actor=actor,
            )
            result = await self._reconcile_locked(force=False, reason="update", actor=actor)
            return {"provider": self.provider_view(domain), "sync": result, "message": message}

    async def check_all_updates(
        self, actor: str | None, *, apply: bool = False
    ) -> list[UpdateCheckResult]:
        async with self._lock:
            results: list[UpdateCheckResult] = []
            to_apply = False
            for domain, record in list(self.state.providers.items()):
                if record.removing:
                    continue
                try:
                    source, package, message = await self._resolve_update_locked(record)
                except (AppError, GitHubError) as err:
                    results.append(
                        UpdateCheckResult(
                            domain=domain,
                            update_available=False,
                            message=str(err),
                            error=True,
                        )
                    )
                    continue
                if package is None or source is None:
                    if record.update is not None:
                        record.update = None
                        self._save_state()
                    results.append(
                        UpdateCheckResult(domain=domain, update_available=False, message=message)
                    )
                    continue
                if apply:
                    self.packages.save(package)
                    self._apply_package_metadata(record, package)
                    record.source = source
                    record.target_hash = package.package_hash
                    record.update = None
                    record.last_error = None
                    record.updated_at = utcnow()
                    to_apply = True
                    self._log(
                        "update",
                        f"Auto-update queued for {record.name} ({domain}) to "
                        f"{source.version_label}.",
                        target=domain,
                        actor=actor,
                    )
                else:
                    record.update = UpdateInfo(source=source, package_hash=package.package_hash)
                    record.updated_at = utcnow()
                results.append(
                    UpdateCheckResult(domain=domain, update_available=True, message=message)
                )
            self._save_state()
            if to_apply:
                await self._reconcile_locked(force=False, reason="auto-update", actor=actor)
            return results

    # ------------------------------------------------------------------ remove

    async def remove(self, domain: str, actor: str | None) -> dict[str, Any]:
        async with self._lock:
            record = self._get_record(domain)
            if not record.removing:
                record.removing = True
                record.target_hash = None
                record.update = None
                record.last_error = None
                record.updated_at = utcnow()
                self._save_state()
                self._log(
                    "remove",
                    f"Removal requested for {record.name} ({domain}). Music Assistant provider "
                    "settings are kept.",
                    target=domain,
                    actor=actor,
                )
            result = await self._reconcile_locked(force=False, reason="remove", actor=actor)
            record_exists = domain in self.state.providers
            return {
                "provider": self.provider_view(domain) if record_exists else None,
                "sync": result,
            }

    async def sync(self, *, force: bool, actor: str | None) -> SyncResult:
        """Manual sync. It bypasses automatic retry backoff."""
        async with self._lock:
            return await self._reconcile_locked(
                force=force,
                reason="manual-sync",
                actor=actor,
                ignore_retry=True,
            )

    async def auto_reconcile(self) -> SyncResult:
        """Background reconciliation. It honours retry backoff after rollback failures."""
        async with self._lock:
            return await self._reconcile_locked(
                force=False,
                reason="reconciler",
                actor="reconciler",
                ignore_retry=False,
            )

    # ----------------------------------------------------------- reconciliation

    def _drop_failed_installs(self, records: dict[str, ProviderRecord] | None = None) -> list[str]:
        """Remove records of first installs that are no longer present anywhere."""
        source = records if records is not None else self.state.providers
        dropped: list[str] = []
        for domain, record in list(source.items()):
            if (
                record.target_hash is None
                and record.applied_hash is None
                and record.failed_hash is not None
                and not record.removing
            ):
                del source[domain]
                dropped.append(domain)
        return dropped

    def _plan_for(
        self, workspace: WorkspaceInfo, records: dict[str, ProviderRecord]
    ) -> tuple[dict[str, str], dict[str, Path], list[str]]:
        desired = self._desired_hashes(records)
        writes = {
            domain: self.packages.path(domain, package_hash)
            for domain, package_hash in desired.items()
            if workspace.managed.get(domain) != package_hash
        }
        removes = sorted(domain for domain in workspace.managed if domain not in desired)
        return desired, writes, removes

    async def _playback_state(self) -> bool | None:
        """Return playback state, or None when verified mode cannot determine it.

        In basic mode (no verified API) the add-on behaves like a container-level
        installer and returns False: there is no playback detection to consult.
        """
        if not self.runtime.ma_verified:
            return False
        client = self._ma_client()
        if client is None:
            return False
        try:
            playing = await client.is_playing()
        except MusicAssistantAuthError as err:
            self.runtime.ma_auth_error = True
            self.runtime.ma_error = str(err)
            self._forget_ma_verification()
            return None
        except MusicAssistantError as err:
            self.runtime.ma_error = f"Playback state unavailable: {err}"
            return None
        finally:
            await client.aclose()
        self.runtime.playing = playing
        return playing

    @staticmethod
    def _config_verification_error(
        desired: dict[str, str],
        configs: list[dict[str, Any]],
        pre_configs: list[dict[str, Any]] | None,
    ) -> str | None:
        """Compare provider instance statuses before and after a restart.

        Manifests are registered before a provider module is imported, so a
        broken update can still appear in ``providers/manifests``. Configured,
        enabled instances that move into the ``error`` state (or stay loading
        longer than the timeout) are what actually proves the update failed.
        """
        before: dict[tuple[str, str], str] = {}
        for item in pre_configs or []:
            key = (str(item.get("domain")), str(item.get("instance_id") or ""))
            before[key] = str(item.get("status") or "").lower()
        for item in configs:
            domain = str(item.get("domain") or "")
            if domain not in desired or item.get("enabled") is False:
                continue
            status = str(item.get("status") or "").lower()
            if not status:
                continue
            key = (domain, str(item.get("instance_id") or ""))
            previous = before.get(key)
            if status == "loading" and previous != "loading":
                return f"provider {domain} is still loading"
            if status == "error" and previous != "error":
                last_error = item.get("last_error")
                if isinstance(last_error, dict):
                    detail = str(last_error.get("message") or "")
                else:
                    detail = str(last_error or "")
                return f"provider {domain} failed to load" + (f": {detail}" if detail else "")
        return None

    async def _verify_after_restart(
        self,
        container_id: str,
        desired: dict[str, str],
        removed: list[str],
        ma_verify: bool,
        pre_configs: list[dict[str, Any]] | None = None,
    ) -> None:
        await self.docker.wait_running(
            container_id, timeout_seconds=float(self.settings.health_timeout_seconds)
        )
        if not ma_verify:
            await asyncio.sleep(2.0)
            return
        deadline = time.monotonic() + self.settings.health_timeout_seconds
        last_error = "Music Assistant did not answer."
        while time.monotonic() < deadline:
            container = await self.docker.get_container(container_id)
            if container is None or not container.running:
                raise DockerError("Music Assistant stopped while it was being verified.")
            client = self._ma_client()
            if client is None:
                break
            try:
                manifests = await self._manifests(client)
                configs = await client.get_provider_configs()
            except MusicAssistantError as err:
                last_error = str(err)
            else:
                domains = {str(item.get("domain")) for item in manifests}
                missing = sorted(set(desired) - domains)
                still_present = sorted(set(removed) & domains)
                if missing or still_present:
                    last_error = (
                        f"missing providers: {missing or 'none'}; "
                        f"removals still present: {still_present or 'none'}"
                    )
                else:
                    config_error = self._config_verification_error(desired, configs, pre_configs)
                    if config_error is None:
                        return
                    last_error = config_error
            finally:
                await client.aclose()
            remaining = deadline - time.monotonic()
            if remaining > 0:
                await asyncio.sleep(min(1.5, remaining))
        raise DockerError(f"Music Assistant did not become healthy after the restart: {last_error}")

    async def _rollback(
        self,
        snapshot: dict[str, ProviderRecord],
        workspace: WorkspaceInfo,
        ma_verify: bool,
        pre_configs: list[dict[str, Any]] | None,
        failure: str,
        actor: str | None,
        reason: str,
    ) -> None:
        """Restore the previous applied provider set after a failed apply."""
        now = utcnow()
        rolled = deepcopy(snapshot)
        for domain, record in rolled.items():
            previous = snapshot[domain]
            if previous.removing:
                if previous.applied_hash:
                    record.removing = False
                    record.target_hash = previous.applied_hash
                    record.source = (previous.last_good_source or previous.source).model_copy()
                record.last_error = failure
                continue
            if previous.target_hash is None:
                record.last_error = failure
                continue
            if previous.applied_hash is not None:
                if previous.target_hash != previous.applied_hash:
                    record.failed_hash = previous.target_hash
                    record.update = None
                record.target_hash = previous.applied_hash
                record.source = (previous.last_good_source or previous.source).model_copy()
            else:
                record.target_hash = None
                record.failed_hash = previous.target_hash
                record.installed_at = None
                record.override_unmanaged = False
            record.last_error = failure
            record.retry_after = None
            record.consecutive_failures = 0
            record.updated_at = now
        self.state.providers = rolled
        self._save_state()

        container_id = workspace.container.id
        try:
            try:
                current = await self.docker.get_container(container_id)
                if current is not None and current.running:
                    rollback_workspace = await self.docker.inspect_workspace(current)
                else:
                    await self.docker.restart(container_id)
                    current = await self.docker.wait_running(container_id, timeout_seconds=20.0)
                    rollback_workspace = await self.docker.inspect_workspace(current)
            except DockerError:
                current = await self.docker.wait_running(container_id, timeout_seconds=20.0)
                rollback_workspace = await self.docker.inspect_workspace(current)

            desired, writes, removes = self._plan_for(rollback_workspace, rolled)
            if writes or removes:
                for package_hash, path in list(writes.items()):
                    if not path.is_dir():
                        raise DockerError(f"Rollback package for {package_hash} is missing.")
                await self.docker.apply_plan(rollback_workspace, writes, removes)
                await self.docker.restart(container_id)
                await self._verify_after_restart(
                    container_id, desired, removes, ma_verify, pre_configs
                )
            # A successful rollback is a stable state; clear backoff so the provider
            # is not retried automatically with the same bad version. A first install
            # that was rolled back cleanly leaves no record at all.
            dropped: list[str] = []
            for domain, record in list(self.state.providers.items()):
                previous = snapshot.get(domain)
                if (
                    previous is not None
                    and previous.applied_hash is None
                    and previous.target_hash is not None
                ):
                    del self.state.providers[domain]
                    dropped.append(domain)
                    continue
                record.retry_after = None
                record.consecutive_failures = 0
            self._save_state()
            for domain in dropped:
                self.packages.delete_provider(domain)
            self.prune_packages()
            self._log(
                "rollback",
                f"Rolled back the failed change ({reason}): {failure}",
                status="error",
                actor=actor,
            )
        except Exception as rollback_error:  # noqa: BLE001 - we must keep the service alive
            _LOGGER.exception("Rollback failed")
            for record in self.state.providers.values():
                if record.last_error:
                    record.consecutive_failures += 1
                    delay = min(3600, 30 * (2 ** min(record.consecutive_failures, 7)))
                    record.retry_after = now + timedelta(seconds=delay)
                    record.last_error = f"{failure} Rollback also failed: {rollback_error}"
            self._save_state()
            self._log(
                "rollback",
                f"Rollback failed after {reason}: {rollback_error}. The previous version will "
                "be retried automatically.",
                status="error",
                actor=actor,
            )

    async def _reconcile_locked(
        self,
        *,
        force: bool,
        reason: str,
        actor: str | None = None,
        ignore_retry: bool = False,
    ) -> SyncResult:
        runtime = await self.refresh_environment()

        def finish(result: SyncResult) -> SyncResult:
            runtime.last_reconcile_at = utcnow()
            runtime.last_result = result
            return result

        if not runtime.docker_available:
            return finish(
                SyncResult(
                    action="error",
                    message=runtime.docker_error
                    or "Docker is not available. Disable Protection mode for this add-on.",
                    changed=self._pending_names(),
                )
            )
        if runtime.container is None:
            return finish(
                SyncResult(
                    action="deferred_stopped",
                    message="Music Assistant container not found. Waiting for it to appear.",
                    changed=self._pending_names(),
                )
            )
        if not runtime.container.running or runtime.workspace is None:
            return finish(
                SyncResult(
                    action="deferred_stopped",
                    message="Music Assistant is stopped. Changes will be applied when it starts.",
                    changed=self._pending_names(),
                )
            )
        workspace = runtime.workspace
        records = self.state.providers
        desired, writes, removes = self._plan_for(workspace, records)

        if not writes and not removes:
            changed = False
            removed_records: list[str] = []
            for domain, record in list(records.items()):
                if record.removing:
                    del records[domain]
                    removed_records.append(domain)
                    changed = True
                    continue
                if record.target_hash and record.applied_hash != record.target_hash:
                    record.applied_hash = record.target_hash
                    record.last_good_hash = record.target_hash
                    record.last_good_source = record.source.model_copy()
                    record.last_error = None
                    record.retry_after = None
                    record.override_unmanaged = False
                    record.installed_at = record.installed_at or utcnow()
                    changed = True
            dropped = self._drop_failed_installs(records)
            if dropped:
                changed = True
            if changed:
                self._save_state()
                for domain in removed_records + dropped:
                    self.packages.delete_provider(domain)
            result = finish(SyncResult(action="noop", message="Everything is in sync."))
            return result

        affected = sorted(set(writes) | set(removes))
        if not force and not ignore_retry:
            now = utcnow()
            retries = [
                records[domain].retry_after
                for domain in writes
                if domain in records and records[domain].retry_after is not None
            ]
            if retries and all(retry is not None and retry > now for retry in retries):
                next_retry = min(retry for retry in retries if retry is not None)
                return finish(
                    SyncResult(
                        action="noop",
                        message=f"Waiting until {next_retry.isoformat()} before retrying.",
                        changed=affected,
                    )
                )

        if not force:
            playing = await self._playback_state()
            if playing is None:
                return finish(
                    SyncResult(
                        action="deferred_api",
                        message=(
                            "The Music Assistant API could not confirm the playback state. "
                            "The restart was deferred; apply the change now to restart anyway."
                        ),
                        changed=affected,
                    )
                )
            if playing:
                return finish(
                    SyncResult(
                        action="deferred_playback",
                        message=(
                            "Music is playing in Music Assistant. The restart was deferred; apply "
                            "the change now or wait until playback stops."
                        ),
                        changed=affected,
                    )
                )

        for domain, path in writes.items():
            if not path.is_dir():
                message = f"Package files for {domain} are missing from the add-on store."
                self._log("sync", message, target=domain, status="error", actor=actor)
                return finish(SyncResult(action="error", message=message, changed=affected))

        ma_verify = bool(self._ma_client() is not None and runtime.ma_verified)
        pre_configs: list[dict[str, Any]] | None = None
        if ma_verify:
            client = self._ma_client()
            if client is not None:
                try:
                    pre_configs = await client.get_provider_configs()
                except MusicAssistantError as err:
                    _LOGGER.warning("Could not read provider configs before applying: %s", err)
                finally:
                    await client.aclose()
        overrides = {
            domain
            for domain in writes
            if domain in records
            and records[domain].override_unmanaged
            and domain in workspace.existing
        }
        snapshot = deepcopy(records)
        try:
            await self.docker.apply_plan(workspace, writes, removes, overrides)
            await self.docker.restart(workspace.container.id)
            await self._verify_after_restart(
                workspace.container.id, desired, removes, ma_verify, pre_configs
            )
        except Exception as err:  # noqa: BLE001 - rollback must run for any failure
            _LOGGER.exception("Applying provider changes failed")
            failure = str(err)
            message = f"Could not apply provider changes: {failure}"
            self._log("sync", message, status="error", actor=actor)
            await self._rollback(
                snapshot, workspace, ma_verify, pre_configs, failure, actor, reason
            )
            return finish(
                SyncResult(
                    action="error",
                    message=message + " The previous state was restored.",
                    restarted=True,
                    changed=affected,
                    code="folder_exists" if isinstance(err, UnmanagedProviderError) else None,
                )
            )

        now = utcnow()
        removed_records: list[str] = []
        for domain, record in list(records.items()):
            if record.removing:
                del records[domain]
                removed_records.append(domain)
                continue
            if record.target_hash:
                record.applied_hash = record.target_hash
                record.last_good_hash = record.target_hash
                record.last_good_source = record.source.model_copy()
                record.installed_at = record.installed_at or now
                record.last_error = None
                record.failed_hash = None
                record.override_unmanaged = False
                record.retry_after = None
                record.consecutive_failures = 0
                record.updated_at = now
        dropped = self._drop_failed_installs(records)
        self._save_state()
        for domain in removed_records + dropped:
            self.packages.delete_provider(domain)
        self.prune_packages()
        result = SyncResult(
            action="applied",
            message="Providers synchronized and Music Assistant restarted.",
            restarted=True,
            changed=affected,
        )
        self._log(
            "sync",
            f"Applied provider changes ({reason}): {', '.join(affected)}.",
            status="ok",
            actor=actor,
        )
        finish(result)
        await self.refresh_environment()
        return runtime.last_result or result

    def _pending_names(self) -> list[str]:
        pending, removals = self._pending_summary()
        return sorted(set(pending) | set(removals))

    # ------------------------------------------------------------------- misc

    def prune_packages(self) -> None:
        """Keep only hashes still referenced by state."""
        for domain, record in self.state.providers.items():
            keep = {
                value
                for value in (record.target_hash, record.applied_hash, record.last_good_hash)
                if value
            }
            self.packages.prune(domain, keep)
