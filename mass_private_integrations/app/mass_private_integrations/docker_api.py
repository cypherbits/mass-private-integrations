"""Docker Engine API access and the Music Assistant container adapter.

Only the Docker socket is used. No shell is involved: archives are uploaded with
the Engine API and small Python helpers run inside the Music Assistant
container with fixed argument lists.
"""

from __future__ import annotations

import asyncio
import io
import json
import re
import tarfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from .errors import DockerError, DockerUnavailableError, UnmanagedProviderError

DEFAULT_SOCKET = "/var/run/docker.sock"
MA_NAME_PATTERN = re.compile(r"^(?:app|addon)_[0-9a-f]+_music_assistant(?:_(?:beta|nightly|dev))?$")
PYTHON_CANDIDATES = ("/app/venv/bin/python", "/app/venv/bin/python3")
MARKER_NAME = ".mass_private_integrations.json"
STAGE_PREFIX = "mass_private_integrations-"

_RESOLVE_SCRIPT = (
    "import pathlib, sysconfig; "
    "print(pathlib.Path(sysconfig.get_path('purelib')) / 'music_assistant' / 'providers')"
)

_WORKSPACE_SCRIPT = r"""
import json, sys
from pathlib import Path

providers = Path(sys.argv[1])
if not providers.is_dir():
    print(json.dumps({"error": "providers directory not found: %s" % providers}))
    sys.exit(2)
managed = {}
existing = []
for child in sorted(providers.iterdir()):
    if child.name.startswith("."):
        continue
    package_hash = None
    if child.is_dir() and not child.is_symlink():
        marker = child / ".mass_private_integrations.json"
        if marker.is_file() and not marker.is_symlink():
            try:
                data = json.loads(marker.read_text(encoding="utf-8"))
                value = data["package_hash"]
                if isinstance(value, str) and value:
                    package_hash = value
            except Exception:
                pass
    if package_hash:
        managed[child.name] = package_hash
    else:
        # Files, symlinks and folders without a valid marker are all foreign.
        existing.append(child.name)
print(json.dumps({"managed": managed, "existing": existing}))
"""

_APPLY_SCRIPT = r"""
import json, shutil, sys
from pathlib import Path

stage = Path(sys.argv[1])
providers = Path(sys.argv[2])
plan = json.loads(sys.argv[3])
writes = plan.get("write", [])
removes = plan.get("remove", [])
overrides = set(plan.get("override", []))
backup = stage / "backup"
backup.mkdir(parents=True, exist_ok=True)
placed = []
removed = []

def safe_domain(domain):
    if not domain or "/" in domain or "\\" in domain or domain in (".", ".."):
        raise RuntimeError("invalid provider domain: %r" % domain)

def path_present(path):
    return path.exists() or path.is_symlink()

def remove_path(path):
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
    elif path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    elif path.exists():
        path.unlink(missing_ok=True)

def managed_hash(target):
    if not target.is_dir() or target.is_symlink():
        return None
    marker = target / ".mass_private_integrations.json"
    if not marker.is_file() or marker.is_symlink():
        return None
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
        value = data["package_hash"]
        return value if isinstance(value, str) and value else None
    except Exception:
        return None

def restore_placed():
    for domain in reversed(placed):
        target = providers / domain
        saved = backup / domain
        remove_path(target)
        if path_present(saved):
            shutil.move(str(saved), str(target))

try:
    if not providers.is_dir():
        raise RuntimeError("providers directory not found")
    for domain in writes + removes + sorted(overrides):
        safe_domain(domain)
    for domain in writes:
        target = providers / domain
        if path_present(target) and managed_hash(target) is None and domain not in overrides:
            raise RuntimeError("refusing to replace unmanaged provider %s" % domain)
        if not (stage / "new" / domain).is_dir():
            raise RuntimeError("staged provider %s is missing" % domain)
    for domain in writes:
        target = providers / domain
        saved = backup / domain
        if path_present(target):
            shutil.move(str(target), str(saved))
        try:
            shutil.move(str(stage / "new" / domain), str(target))
        except Exception:
            if path_present(saved) and not path_present(target):
                shutil.move(str(saved), str(target))
            raise
        placed.append(domain)
    for domain in removes:
        target = providers / domain
        if path_present(target):
            if managed_hash(target) is None:
                raise RuntimeError("refusing to remove unmanaged provider %s" % domain)
            shutil.move(str(target), str(backup / ("removed-" + domain)))
            removed.append(domain)
    print(json.dumps({"ok": True}))
except Exception as exc:
    restore_placed()
    for domain in removed:
        saved = backup / ("removed-" + domain)
        target = providers / domain
        if path_present(saved) and not path_present(target):
            shutil.move(str(saved), str(target))
    print(json.dumps({"ok": False, "error": str(exc)}))
    sys.exit(1)
finally:
    shutil.rmtree(stage, ignore_errors=True)
"""


@dataclass(frozen=True)
class ContainerInfo:
    """What the manager needs to know about a Docker container."""

    id: str
    name: str
    image: str
    running: bool
    status: str
    labels: dict[str, str] = field(default_factory=dict)
    created: str | None = None


@dataclass(frozen=True)
class ExecResult:
    """Result of a command executed inside a container."""

    exit_code: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class WorkspaceInfo:
    """The provider workspace found inside a running Music Assistant container."""

    container: ContainerInfo
    python_executable: str
    providers_dir: str
    managed: dict[str, str]
    existing: list[str]


def _demultiplex(data: bytes) -> bytes:
    """Decode Docker's multiplexed non-TTY stream frames."""
    if not data:
        return b""
    output = bytearray()
    offset = 0
    framed = True
    while offset + 8 <= len(data):
        stream_type = data[offset]
        size = int.from_bytes(data[offset + 4 : offset + 8], "big")
        if stream_type not in (0, 1, 2) or offset + 8 + size > len(data):
            framed = False
            break
        output.extend(data[offset + 8 : offset + 8 + size])
        offset += 8 + size
    if framed and offset == len(data):
        return bytes(output)
    return data


class DockerClient:
    """Minimal Docker Engine client over a Unix socket."""

    def __init__(
        self,
        socket_path: str = DEFAULT_SOCKET,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.socket_path = socket_path
        if transport is None:
            transport = httpx.AsyncHTTPTransport(uds=socket_path)
        self._client = httpx.AsyncClient(
            base_url="http://docker",
            transport=transport,
            timeout=httpx.Timeout(30.0, connect=10.0),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._client.request(method, path, **kwargs)
        except (httpx.ConnectError, httpx.ConnectTimeout) as err:
            raise DockerUnavailableError(
                "Cannot reach the Docker socket. Disable Protection mode for this add-on."
            ) from err
        except httpx.HTTPError as err:
            raise DockerError(f"Docker request failed: {err}") from err
        if response.status_code >= 400:
            detail = response.text.strip()[:500]
            raise DockerError(f"Docker answered HTTP {response.status_code}: {detail}")
        return response

    async def ping(self) -> None:
        await self._request("GET", "/_ping")

    async def list_containers(self) -> list[dict[str, Any]]:
        response = await self._request("GET", "/containers/json", params={"all": "1"})
        payload = response.json()
        if not isinstance(payload, list):
            raise DockerError("Docker returned an unexpected container list.")
        return payload

    async def inspect_container(self, container_id: str) -> dict[str, Any]:
        response = await self._request("GET", f"/containers/{quote(container_id, safe='')}/json")
        payload = response.json()
        if not isinstance(payload, dict):
            raise DockerError("Docker returned an unexpected container description.")
        return payload

    async def exec(
        self, container_id: str, command: list[str], *, timeout_seconds: float = 30.0
    ) -> ExecResult:
        container = quote(container_id, safe="")
        created = await self._request(
            "POST",
            f"/containers/{container}/exec",
            json={
                "AttachStdout": True,
                "AttachStderr": True,
                "Tty": False,
                "Cmd": command,
            },
        )
        exec_id = created.json().get("Id")
        if not isinstance(exec_id, str):
            raise DockerError("Docker did not return an exec id.")
        started = await self._request(
            "POST",
            f"/exec/{quote(exec_id, safe='')}/start",
            json={"Detach": False, "Tty": False},
            timeout=httpx.Timeout(timeout_seconds, connect=10.0),
        )
        inspected = await self._request("GET", f"/exec/{quote(exec_id, safe='')}/json")
        exit_code = inspected.json().get("ExitCode")
        raw = _demultiplex(started.content)
        return ExecResult(
            exit_code=exit_code if isinstance(exit_code, int) else -1,
            stdout=raw.decode("utf-8", errors="replace"),
            stderr="",
        )

    async def upload_archive(self, container_id: str, path: str, data: bytes) -> None:
        await self._request(
            "PUT",
            f"/containers/{quote(container_id, safe='')}/archive",
            params={"path": path},
            content=data,
            headers={"Content-Type": "application/x-tar"},
            timeout=httpx.Timeout(120.0, connect=10.0),
        )

    async def restart(self, container_id: str, *, restart_timeout: int = 15) -> None:
        await self._request(
            "POST",
            f"/containers/{quote(container_id, safe='')}/restart",
            params={"t": str(restart_timeout)},
            timeout=httpx.Timeout(restart_timeout + 45.0, connect=10.0),
        )


class DockerAdapter:
    """Finds Music Assistant and reconciles provider folders inside its container."""

    def __init__(self, client: DockerClient) -> None:
        self.client = client

    async def ping(self) -> None:
        """Confirm that the Docker daemon answers."""
        await self.client.ping()

    @staticmethod
    def _container_from_summary(raw: dict[str, Any]) -> ContainerInfo:
        names = raw.get("Names") or []
        name = str(names[0]).lstrip("/") if names else ""
        labels = raw.get("Labels") or {}
        return ContainerInfo(
            id=str(raw.get("Id") or ""),
            name=name,
            image=str(raw.get("Image") or ""),
            running=str(raw.get("State") or "").lower() == "running",
            status=str(raw.get("Status") or raw.get("State") or ""),
            labels={str(k): str(v) for k, v in labels.items()},
            created=str(raw.get("Created") or ""),
        )

    @classmethod
    def _is_ma_candidate(cls, container: ContainerInfo) -> bool:
        if MA_NAME_PATTERN.match(container.name):
            return True
        label_values = " ".join(
            f"{key}={value}" for key, value in container.labels.items() if key.startswith("io.hass")
        ).lower()
        if "music_assistant" in label_values or "music-assistant" in label_values:
            return True
        image = container.image.lower()
        return "music-assistant/server" in image or "music_assistant" in image

    async def find_container(self, preferred: str = "auto") -> ContainerInfo | None:
        """Find the Music Assistant container, preferring a running one."""
        raw_containers = await self.client.list_containers()
        containers = [self._container_from_summary(raw) for raw in raw_containers]
        preferred = (preferred or "auto").strip()
        if preferred and preferred != "auto":
            matches = [
                container
                for container in containers
                if container.name == preferred.lstrip("/")
                or container.id == preferred
                or container.id.startswith(preferred)
            ]
            candidates = matches
        else:
            candidates = [container for container in containers if self._is_ma_candidate(container)]
        if not candidates:
            return None
        candidates.sort(
            key=lambda container: (
                container.running,
                "music_assistant" in container.name or "music-assistant" in container.name,
                container.created or "",
            ),
            reverse=True,
        )
        chosen = candidates[0]
        # The summary has the authoritative container state.
        return chosen

    async def _resolve_python(self, container_id: str) -> str:
        errors: list[str] = []
        for candidate in PYTHON_CANDIDATES:
            result = await self.client.exec(container_id, [candidate, "-c", _RESOLVE_SCRIPT])
            if result.exit_code == 0 and result.stdout.strip().startswith("/"):
                return candidate
            errors.append(f"{candidate}: {result.stdout.strip()[:120]}")
        raise DockerError(
            "Could not find the Music Assistant Python environment in the container "
            f"({' ; '.join(errors) or 'no candidates worked'})."
        )

    async def inspect_workspace(self, container: ContainerInfo) -> WorkspaceInfo:
        """Read the installed providers and our markers inside a running container."""
        if not container.running:
            raise DockerError("The Music Assistant container is not running.")
        python = await self._resolve_python(container.id)
        resolved = await self.client.exec(container.id, [python, "-c", _RESOLVE_SCRIPT])
        if resolved.exit_code != 0 or not resolved.stdout.strip():
            raise DockerError("Could not resolve the Music Assistant providers directory.")
        providers_dir = resolved.stdout.strip().splitlines()[-1]
        inspected = await self.client.exec(
            container.id, [python, "-I", "-c", _WORKSPACE_SCRIPT, providers_dir]
        )
        if inspected.exit_code != 0:
            raise DockerError(
                "Could not inspect the Music Assistant providers directory: "
                f"{inspected.stdout.strip()[:300]}"
            )
        try:
            payload = json.loads(inspected.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError) as err:
            raise DockerError("The container workspace inspection returned invalid data.") from err
        if not isinstance(payload, dict) or "managed" not in payload:
            raise DockerError(str(payload.get("error") if isinstance(payload, dict) else payload))
        return WorkspaceInfo(
            container=container,
            python_executable=python,
            providers_dir=providers_dir,
            managed={str(k): str(v) for k, v in payload["managed"].items()},
            existing=[str(item) for item in payload["existing"]],
        )

    @staticmethod
    def _build_upload_tar(
        stage: str,
        writes: dict[str, Path],
    ) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            for domain, folder in sorted(writes.items()):
                root = Path(folder)
                if not root.is_dir():
                    raise DockerError(
                        f"Package files for {domain} are missing from the add-on store."
                    )
                for path in sorted(root.rglob("*")):
                    if not path.is_file():
                        continue
                    rel = path.relative_to(root)
                    if str(rel) == MARKER_NAME:
                        continue
                    archive.add(
                        path, arcname=f"{stage}/new/{domain}/{rel.as_posix()}", recursive=False
                    )
                marker = json.dumps({"package_hash": folder.name, "domain": domain}).encode("utf-8")
                info = tarfile.TarInfo(f"{stage}/new/{domain}/{MARKER_NAME}")
                info.size = len(marker)
                info.mode = 0o644
                archive.addfile(info, io.BytesIO(marker))
        return buffer.getvalue()

    async def apply_plan(
        self,
        workspace: WorkspaceInfo,
        writes: dict[str, Path],
        removes: list[str],
        overrides: set[str] | None = None,
    ) -> None:
        """Upload changed providers and swap them in, rolling back on error.

        ``overrides`` lists domains whose existing folder has no ownership marker
        and may be replaced because the user explicitly requested an override.
        """
        container_id = workspace.container.id
        # Stage next to providers instead of /tmp: the official Music Assistant
        # add-on mounts /tmp as tmpfs, where Docker's archive upload is not
        # visible to processes started by docker exec. The leading dot keeps
        # Music Assistant and our workspace inspector from treating it as a provider.
        providers_dir = workspace.providers_dir.rstrip("/")
        stage = f".{STAGE_PREFIX}{uuid.uuid4().hex[:12]}"
        archive = self._build_upload_tar(stage, writes)
        await self.client.upload_archive(container_id, providers_dir, archive)
        plan = json.dumps(
            {
                "write": sorted(writes),
                "remove": sorted(removes),
                "override": sorted(overrides or ()),
            }
        )
        result = await self.client.exec(
            container_id,
            [
                workspace.python_executable,
                "-I",
                "-c",
                _APPLY_SCRIPT,
                f"{providers_dir}/{stage}",
                workspace.providers_dir,
                plan,
            ],
            timeout_seconds=60.0,
        )
        try:
            payload = json.loads(result.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            payload = None
        if result.exit_code != 0 or not isinstance(payload, dict) or not payload.get("ok"):
            error = (
                payload.get("error") if isinstance(payload, dict) else result.stdout.strip()[:300]
            )
            message = f"Could not update providers in the container: {error}"
            if isinstance(error, str) and error.startswith("refusing to "):
                raise UnmanagedProviderError(message)
            raise DockerError(message)

    async def restart(self, container_id: str) -> None:
        await self.client.restart(container_id)

    async def get_container(self, container_id: str) -> ContainerInfo | None:
        try:
            raw = await self.client.inspect_container(container_id)
        except DockerError as err:
            if "HTTP 404" in str(err):
                return None
            raise
        state = raw.get("State") or {}
        config = raw.get("Config") or {}
        labels = config.get("Labels") or {}
        return ContainerInfo(
            id=str(raw.get("Id") or container_id),
            name=str(raw.get("Name") or "").lstrip("/"),
            image=str(config.get("Image") or ""),
            running=bool(state.get("Running")),
            status=str(state.get("Status") or ""),
            labels={str(k): str(v) for k, v in labels.items()},
            created=str(raw.get("Created") or ""),
        )

    async def wait_running(
        self,
        container_id: str,
        *,
        timeout_seconds: float,
        stable_seconds: float = 1.5,
        poll_seconds: float = 1.0,
    ) -> ContainerInfo:
        """Wait until the container is running and stays running briefly."""
        deadline = time.monotonic() + timeout_seconds
        running_since: float | None = None
        last: ContainerInfo | None = None
        while time.monotonic() < deadline:
            last = await self.get_container(container_id)
            now = time.monotonic()
            if last is None:
                running_since = None
            elif last.running:
                if running_since is None:
                    running_since = now
                elif now - running_since >= stable_seconds:
                    return last
            else:
                running_since = None
            await asyncio.sleep(poll_seconds)
        state = last.status if last else "missing"
        raise DockerError(
            f"Music Assistant did not stay running within {int(timeout_seconds)} seconds "
            f"(state: {state})."
        )
