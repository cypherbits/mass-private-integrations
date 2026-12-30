"""Shared test helpers and fakes."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path
from typing import Any

from mass_private_integrations.docker_api import ContainerInfo, WorkspaceInfo
from mass_private_integrations.errors import (
    DockerError,
    DockerUnavailableError,
    MusicAssistantAuthError,
    MusicAssistantError,
    UnmanagedProviderError,
)
from mass_private_integrations.models import SourceInfo
from mass_private_integrations.util import parse_repository


def make_tarball(files: dict[str, str | bytes], top: str = "repo-abc1234") -> bytes:
    """Build a GitHub-style gzipped tarball with a single root folder."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for rel, content in files.items():
            raw = content.encode("utf-8") if isinstance(content, str) else content
            info = tarfile.TarInfo(f"{top}/{rel}")
            info.size = len(raw)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(raw))
    return buffer.getvalue()


def provider_files(
    domain: str = "sample_music",
    *,
    name: str = "Sample Music",
    provider_type: str = "music",
    requirements: list[str] | None = None,
    version: str | None = None,
    marker: str | None = None,
) -> dict[str, str]:
    manifest: dict[str, Any] = {
        "type": provider_type,
        "domain": domain,
        "name": name,
        "description": "A test provider",
        "requirements": requirements or [],
    }
    if version:
        manifest["version"] = version
    files = {
        f"{domain}/manifest.json": json.dumps(manifest),
        f"{domain}/__init__.py": f'"""Provider {domain} {marker or "v1"}."""\n',
    }
    return files


def provider_tarball(
    domain: str = "sample_music",
    *,
    layout: str = "top",
    marker: str = "v1",
    name: str = "Sample Music",
    requirements: list[str] | None = None,
    version: str | None = None,
    top: str = "repo-abc1234",
) -> bytes:
    files = provider_files(
        domain, name=name, marker=marker, requirements=requirements, version=version
    )
    if layout == "providers":
        remapped = {}
        for path, content in files.items():
            folder, rest = path.split("/", 1)
            remapped[f"providers/{folder}/{rest}"] = content
        files = remapped
    elif layout == "provider":
        files = {f"provider/{path.split('/', 1)[1]}": content for path, content in files.items()}
    return make_tarball(files, top=top)


class FakeDockerClient:
    async def aclose(self) -> None:
        return None


class FakeDocker:
    """In-memory Music Assistant container used by service tests."""

    def __init__(self) -> None:
        self.client = FakeDockerClient()
        self.available = True
        self.container: ContainerInfo | None = ContainerInfo(
            id="a" * 64,
            name="app_abc123_music_assistant",
            image="ghcr.io/music-assistant/server:2.11.3",
            running=True,
            status="running",
        )
        self.managed: dict[str, tuple[str, dict[str, bytes]]] = {}
        self.existing: set[str] = set()
        self.native: set[str] = set()
        self.builtin: set[str] = {"spotify", "ytmusic", "local_file"}
        self.restart_count = 0
        self.restart_errors_remaining = 0
        self.broken_hashes: set[str] = set()
        # Package hashes whose configured provider instance fails to load.
        self.broken_config_hashes: set[str] = set()
        self.foreign_on_apply: set[str] = set()
        self.apply_error: str | None = None
        self.workspace_calls = 0

    async def ping(self) -> None:
        if not self.available:
            raise DockerUnavailableError("Cannot reach the Docker socket.")

    async def find_container(self, preferred: str = "auto") -> ContainerInfo | None:
        if not self.available:
            return None
        return self.container

    async def inspect_workspace(self, container: ContainerInfo) -> WorkspaceInfo:
        self.workspace_calls += 1
        if not container.running:
            raise DockerError("The Music Assistant container is not running.")
        return WorkspaceInfo(
            container=container,
            python_executable="/app/venv/bin/python",
            providers_dir="/app/venv/lib/python3.14/site-packages/music_assistant/providers",
            managed={domain: package_hash for domain, (package_hash, _) in self.managed.items()},
            existing=sorted(self.existing),
        )

    async def apply_plan(
        self,
        workspace: WorkspaceInfo,
        writes: dict[str, Path],
        removes: list[str],
        overrides: set[str] | None = None,
    ) -> None:
        if self.apply_error:
            raise DockerError(self.apply_error)
        for domain in writes:
            if domain in self.foreign_on_apply:
                self.existing.add(domain)
                self.foreign_on_apply.discard(domain)
        allowed = set(overrides or ())
        for domain in writes:
            if domain in self.existing and domain not in allowed:
                raise UnmanagedProviderError(
                    f"Could not update providers in the container: "
                    f"refusing to replace unmanaged provider {domain}"
                )
        for domain in removes:
            if domain in self.existing:
                raise UnmanagedProviderError(
                    f"Could not update providers in the container: "
                    f"refusing to remove unmanaged provider {domain}"
                )
        for domain, folder in writes.items():
            files = {
                path.relative_to(folder).as_posix(): path.read_bytes()
                for path in folder.rglob("*")
                if path.is_file()
            }
            self.managed[domain] = (folder.name, files)
            self.existing.discard(domain)
        for domain in removes:
            self.managed.pop(domain, None)

    async def restart(self, container_id: str) -> None:
        if self.restart_errors_remaining > 0:
            self.restart_errors_remaining -= 1
            raise DockerError("simulated restart failure")
        if self.container is None or self.container.id != container_id:
            raise DockerError("container is gone")
        self.restart_count += 1

    async def get_container(self, container_id: str) -> ContainerInfo | None:
        if self.container is None or self.container.id != container_id:
            return None
        return self.container

    async def wait_running(
        self,
        container_id: str,
        *,
        timeout_seconds: float,
        stable_seconds: float = 0.0,
        poll_seconds: float = 0.0,
    ) -> ContainerInfo:
        container = await self.get_container(container_id)
        if container is None or not container.running:
            raise DockerError("Music Assistant did not stay running.")
        return container

    def recreate_container(self) -> None:
        """Simulate Supervisor recreating the container from its immutable image."""
        self.container = ContainerInfo(
            id="b" * 64,
            name="app_abc123_music_assistant",
            image="ghcr.io/music-assistant/server:2.11.4",
            running=True,
            status="running",
        )
        self.managed.clear()


class FakeMA:
    """In-memory Music Assistant API backed by the fake container's manifests."""

    def __init__(self, docker: FakeDocker) -> None:
        self.docker = docker
        self.playing = False
        self.info = {"server_version": "2.11.3", "name": "Music Assistant"}
        self.auth_error = False
        self.playback_error = False
        self.configured_domains: set[str] = set()
        self.loading_hashes: set[str] = set()

    def _broken(self) -> bool:
        return any(
            package_hash in self.docker.broken_hashes
            for package_hash, _ in self.docker.managed.values()
        )

    async def get_info(self) -> dict[str, Any]:
        # info is unauthenticated in Music Assistant and stays available even
        # when the token is rejected; auth errors surface on protected commands.
        if self._broken():
            raise MusicAssistantError("Could not reach Music Assistant: connection refused")
        return self.info

    async def get_manifests(self) -> list[dict[str, Any]]:
        if self.auth_error:
            raise MusicAssistantAuthError(
                "Music Assistant rejected the token or it lacks administrator permissions."
            )
        if self._broken():
            raise MusicAssistantError("Could not reach Music Assistant: connection refused")
        domains = set(self.docker.builtin) | set(self.docker.existing)
        domains |= set(self.docker.native) | set(self.docker.managed)
        return [{"domain": domain, "name": domain} for domain in sorted(domains)]

    async def get_provider_configs(self) -> list[dict[str, Any]]:
        if self.auth_error:
            raise MusicAssistantAuthError(
                "Music Assistant rejected the token or it lacks administrator permissions."
            )
        if self._broken():
            raise MusicAssistantError("Could not reach Music Assistant: connection refused")
        configs: list[dict[str, Any]] = []
        for domain, (package_hash, _files) in sorted(self.docker.managed.items()):
            if domain not in self.configured_domains:
                continue
            if package_hash in self.loading_hashes:
                status, last_error = "loading", None
            elif package_hash in self.docker.broken_config_hashes:
                status, last_error = "error", {"message": "import failed"}
            else:
                status, last_error = "loaded", None
            configs.append(
                {
                    "domain": domain,
                    "instance_id": f"{domain}_instance",
                    "enabled": True,
                    "status": status,
                    "last_error": last_error,
                }
            )
        return configs

    async def verify_admin(self) -> list[dict[str, Any]]:
        manifests = await self.get_manifests()
        await self.is_playing()
        return manifests

    async def is_playing(self) -> bool:
        if self.auth_error:
            raise MusicAssistantAuthError(
                "Music Assistant rejected the token or it lacks administrator permissions."
            )
        if self.playback_error:
            raise MusicAssistantError("Could not reach Music Assistant: connection refused")
        return self.playing

    async def aclose(self) -> None:
        return None


class FakeGitHub:
    """In-memory GitHub refs and tarballs."""

    def __init__(self) -> None:
        self.default_branches: dict[str, str] = {}
        self.releases: dict[str, tuple[str, str]] = {}
        self.branches: dict[str, dict[str, tuple[str, str]]] = {}
        self.tags: dict[str, dict[str, tuple[str, str]]] = {}
        self.tarballs: dict[tuple[str, str], bytes] = {}
        self.repositories: list[dict[str, Any]] = []
        self.token = ""

    def set_token(self, token: str | None) -> None:
        self.token = token or ""

    def add_branch(
        self, repository: str, branch: str, commit: str, tarball: bytes, *, default: bool = False
    ) -> None:
        repo = parse_repository(repository)
        self.branches.setdefault(repo, {})[branch] = (commit, f"{branch}@{commit[:7]}")
        self.tarballs[(repo, commit)] = tarball
        if default or repo not in self.default_branches:
            self.default_branches[repo] = branch

    def add_release(self, repository: str, tag: str, commit: str, tarball: bytes) -> None:
        repo = parse_repository(repository)
        self.releases[repo] = (tag, commit)
        self.tarballs[(repo, commit)] = tarball

    def add_tag(self, repository: str, tag: str, commit: str, tarball: bytes) -> None:
        repo = parse_repository(repository)
        self.tags.setdefault(repo, {})[tag] = (commit, tag)
        self.tarballs[(repo, commit)] = tarball

    async def resolve_source(self, repository: str, ref_type: str, ref: str | None) -> SourceInfo:
        repo = parse_repository(repository)
        if ref_type == "release":
            tag, commit = self.releases[repo]
            return SourceInfo(
                repository=repo,
                ref_type="release",
                ref=None,
                commit_sha=commit,
                version_label=tag,
            )
        if ref_type == "branch":
            branch = (ref or "").strip() or self.default_branches[repo]
            commit, label = self.branches[repo][branch]
            return SourceInfo(
                repository=repo,
                ref_type="branch",
                ref=branch,
                commit_sha=commit,
                version_label=label,
            )
        if ref_type == "tag":
            assert ref is not None
            commit, label = self.tags[repo][ref]
            return SourceInfo(
                repository=repo, ref_type="tag", ref=ref, commit_sha=commit, version_label=label
            )
        assert ref is not None
        commit = ref
        return SourceInfo(
            repository=repo,
            ref_type="commit",
            ref=commit,
            commit_sha=commit,
            version_label=commit[:7],
        )

    async def download_tarball(self, repository: str, ref: str) -> bytes:
        key = (parse_repository(repository), ref)
        if key not in self.tarballs:
            from mass_private_integrations.errors import GitHubError

            raise GitHubError("simulated download failure")
        return self.tarballs[key]

    async def list_repositories(self) -> list[dict[str, Any]]:
        return self.repositories

    async def aclose(self) -> None:
        return None
