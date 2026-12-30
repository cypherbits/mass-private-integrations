"""Container helper scripts and Docker stream decoding."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

from mass_private_integrations.docker_api import (
    _APPLY_SCRIPT,
    _WORKSPACE_SCRIPT,
    MARKER_NAME,
    ContainerInfo,
    DockerAdapter,
    ExecResult,
    WorkspaceInfo,
    _demultiplex,
)
from mass_private_integrations.models import utcnow


def _write_provider(root: Path, domain: str, marker: str) -> Path:
    folder = root / domain
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(
        json.dumps({"domain": domain, "name": domain}), encoding="utf-8"
    )
    (folder / MARKER_NAME).write_text(
        json.dumps({"package_hash": marker, "domain": domain}), encoding="utf-8"
    )
    return folder


def _run_apply(stage: Path, providers: Path, plan: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-c", _APPLY_SCRIPT, str(stage), str(providers), json.dumps(plan)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_apply_script_writes_updates_and_removes(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    _write_provider(providers, "old", "hash-old")
    _write_provider(providers, "update", "hash-1")
    stage = tmp_path / "stage"
    (stage / "new" / "added").mkdir(parents=True)
    (stage / "new" / "added" / "manifest.json").write_text("{}", encoding="utf-8")
    (stage / "new" / "update").mkdir(parents=True)
    (stage / "new" / "update" / "manifest.json").write_text('{"v":2}', encoding="utf-8")

    result = _run_apply(stage, providers, {"write": ["added", "update"], "remove": ["old"]})
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.strip())["ok"] is True
    assert (providers / "added" / "manifest.json").is_file()
    assert (providers / "update" / "manifest.json").read_text(encoding="utf-8") == '{"v":2}'
    assert not (providers / "old").exists()
    assert not stage.exists()


def test_apply_script_refuses_unmanaged_provider_and_changes_nothing(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    foreign = providers / "foreign"
    foreign.mkdir()
    (foreign / "keep.txt").write_text("do not touch", encoding="utf-8")
    stage = tmp_path / "stage"
    (stage / "new" / "foreign").mkdir(parents=True)
    (stage / "new" / "foreign" / "x.py").write_text("x", encoding="utf-8")

    result = _run_apply(stage, providers, {"write": ["foreign"], "remove": []})
    assert result.returncode == 1
    payload = json.loads(result.stdout.strip())
    assert payload["ok"] is False
    assert "unmanaged provider" in payload["error"]
    assert (foreign / "keep.txt").read_text(encoding="utf-8") == "do not touch"
    assert not (foreign / "x.py").exists()
    assert not stage.exists()


def test_apply_script_treats_a_file_as_an_unmanaged_provider(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    leftover = providers / "leftover"
    leftover.write_text("old", encoding="utf-8")
    stage = tmp_path / "stage"
    (stage / "new" / "leftover").mkdir(parents=True)
    (stage / "new" / "leftover" / "manifest.json").write_text("{}", encoding="utf-8")

    refused = _run_apply(stage, providers, {"write": ["leftover"], "remove": []})
    assert refused.returncode == 1
    assert "refusing to replace unmanaged provider leftover" in refused.stdout
    assert leftover.read_text(encoding="utf-8") == "old"

    stage2 = tmp_path / "stage2"
    (stage2 / "new" / "leftover").mkdir(parents=True)
    (stage2 / "new" / "leftover" / "manifest.json").write_text('{"v":2}', encoding="utf-8")
    replaced = _run_apply(
        stage2, providers, {"write": ["leftover"], "remove": [], "override": ["leftover"]}
    )
    assert replaced.returncode == 0, replaced.stdout
    assert (providers / "leftover" / "manifest.json").read_text(encoding="utf-8") == '{"v":2}'


def test_apply_script_replaces_unmanaged_provider_only_with_override(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    foreign = providers / "foreign"
    foreign.mkdir()
    (foreign / "old.txt").write_text("old", encoding="utf-8")
    stage = tmp_path / "stage"
    (stage / "new" / "foreign").mkdir(parents=True)
    (stage / "new" / "foreign" / "manifest.json").write_text('{"v":2}', encoding="utf-8")

    result = _run_apply(
        stage, providers, {"write": ["foreign"], "remove": [], "override": ["foreign"]}
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout.strip())["ok"] is True
    assert (providers / "foreign" / "manifest.json").read_text(encoding="utf-8") == '{"v":2}'
    assert not (providers / "foreign" / "old.txt").exists()
    assert not stage.exists()


def test_apply_script_refuses_removing_unmanaged_provider(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    foreign = providers / "foreign"
    foreign.mkdir()
    stage = tmp_path / "stage"
    stage.mkdir()
    result = _run_apply(stage, providers, {"write": [], "remove": ["foreign"]})
    assert result.returncode == 1
    assert foreign.is_dir()


def test_workspace_script_separates_managed_from_foreign(tmp_path: Path) -> None:
    providers = tmp_path / "providers"
    providers.mkdir()
    _write_provider(providers, "managed", "abc123")
    foreign = providers / "foreign"
    foreign.mkdir()
    broken_marker = providers / "broken"
    broken_marker.mkdir()
    (broken_marker / MARKER_NAME).write_text("not-json", encoding="utf-8")
    (providers / "loose_file").write_text("old leftover", encoding="utf-8")

    result = subprocess.run(
        [sys.executable, "-I", "-c", _WORKSPACE_SCRIPT, str(providers)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    payload = json.loads(result.stdout.strip())
    assert payload["managed"] == {"managed": "abc123"}
    assert payload["existing"] == ["broken", "foreign", "loose_file"]


def test_upload_tar_contains_files_and_owned_marker(tmp_path: Path) -> None:
    source = tmp_path / MARKER_NAME.replace(MARKER_NAME, "abc123")
    source.mkdir()
    (source / "manifest.json").write_text("{}", encoding="utf-8")
    (source / "sub").mkdir()
    (source / "sub" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    (source / MARKER_NAME).write_text("malicious", encoding="utf-8")
    data = DockerAdapter._build_upload_tar("stage-1", {"demo": source})
    with tarfile.open(fileobj=io.BytesIO(data), mode="r") as archive:
        names = archive.getnames()
        marker = archive.extractfile(f"stage-1/new/demo/{MARKER_NAME}")
        assert marker is not None
        assert json.loads(marker.read().decode())["package_hash"] == "abc123"
    assert "stage-1/new/demo/manifest.json" in names
    assert "stage-1/new/demo/sub/mod.py" in names


async def test_apply_plan_stages_next_to_providers_not_in_tmp(tmp_path: Path) -> None:
    class FakeClient:
        def __init__(self) -> None:
            self.upload_path: str | None = None
            self.upload_data = b""
            self.command: list[str] = []

        async def upload_archive(self, container_id: str, path: str, data: bytes) -> None:
            self.upload_path = path
            self.upload_data = data

        async def exec(
            self, container_id: str, command: list[str], *, timeout_seconds: float = 30.0
        ) -> ExecResult:
            self.command = command
            return ExecResult(0, '{"ok": true}', "")

    source = tmp_path / "hash1"
    source.mkdir()
    (source / "manifest.json").write_text("{}", encoding="utf-8")
    providers_dir = "/app/venv/lib/python3.14/site-packages/music_assistant/providers"
    workspace = WorkspaceInfo(
        container=ContainerInfo(id="a" * 64, name="ma", image="ma", running=True, status="running"),
        python_executable="/app/venv/bin/python",
        providers_dir=providers_dir,
        managed={},
        existing=[],
    )
    client = FakeClient()
    adapter = DockerAdapter(client)  # type: ignore[arg-type]

    await adapter.apply_plan(workspace, {"demo": source}, [])

    assert client.upload_path == providers_dir
    with tarfile.open(fileobj=io.BytesIO(client.upload_data), mode="r") as archive:
        top = archive.getnames()[0].split("/", 1)[0]
    assert top.startswith(".mass_private_integrations-")
    assert client.command[4] == f"{providers_dir}/{top}"
    assert "/tmp/" not in client.command[4]
    assert client.command[5] == providers_dir


def test_demultiplex_decodes_frames_and_falls_back_to_raw() -> None:
    frame = bytes([1, 0, 0, 0]) + (5).to_bytes(4, "big") + b"hello"
    stderr = bytes([2, 0, 0, 0]) + (3).to_bytes(4, "big") + b"err"
    assert _demultiplex(frame + stderr) == b"helloerr"
    assert _demultiplex(b"plain output") == b"plain output"
    assert _demultiplex(b"") == b""
    assert utcnow().tzinfo is not None
