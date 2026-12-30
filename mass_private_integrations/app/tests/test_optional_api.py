"""Optional Music Assistant API: basic mode, verified mode and fallbacks."""

from __future__ import annotations

from pathlib import Path

from mass_private_integrations.archive import extract_providers
from mass_private_integrations.models import (
    InstallRequest,
    Secrets,
    Settings,
    SettingsUpdate,
)
from mass_private_integrations.packages import PackageStore
from mass_private_integrations.service import ManagerService
from mass_private_integrations.store import Store
from tests.helpers import FakeDocker, FakeGitHub, FakeMA, provider_tarball

REPO = "owner/repo"
C1 = "1" * 40
C2 = "2" * 40
DOMAIN = "sample_music"


def add_release(github: FakeGitHub, tag: str = "v1.0.0", commit: str = C1) -> bytes:
    tarball = provider_tarball(DOMAIN, top=f"repo-{commit[:7]}")
    github.add_release(REPO, tag, commit, tarball)
    return tarball


def add_branch(
    github: FakeGitHub,
    commit: str,
    marker: str = "v1",
    *,
    name: str = "Sample Music",
    requirements: list[str] | None = None,
) -> bytes:
    tarball = provider_tarball(
        DOMAIN,
        marker=marker,
        name=name,
        requirements=requirements,
        top=f"repo-{commit[:7]}",
    )
    github.add_branch(REPO, "main", commit, tarball, default=True)
    return tarball


def make_service(
    tmp_path: Path,
    *,
    ma_url: str,
    ma_token: str,
) -> tuple[ManagerService, FakeDocker, FakeGitHub, FakeMA, Store]:
    store = Store(tmp_path / "data")
    store.save_settings(Settings(ma_url=ma_url, health_timeout_seconds=15))
    store.save_secrets(Secrets(github_token="ghp_test", ma_token=ma_token))
    packages = PackageStore(store.packages_dir)
    docker = FakeDocker()
    github = FakeGitHub()
    ma = FakeMA(docker)
    service = ManagerService(
        store,
        packages,
        github,  # type: ignore[arg-type]
        docker,  # type: ignore[arg-type]
        ma_factory=lambda url, token: ma,  # type: ignore[arg-type,return-value]
    )
    return service, docker, github, ma, store


async def test_basic_mode_without_api_installs_like_a_watcher(tmp_path: Path) -> None:
    service, docker, github, ma, _store = make_service(tmp_path, ma_url="", ma_token="")
    ma.playing = True  # No API is configured, so playback is not consulted.
    add_release(github)

    result = await service.install(
        InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN), "tester"
    )

    assert result["sync"].action == "applied"
    assert DOMAIN in docker.managed
    status = await service.status()
    assert status["music_assistant"]["mode"] == "disabled"
    assert status["music_assistant"]["verified"] is False


async def test_rejected_token_falls_back_to_basic_mode_without_rollback(tmp_path: Path) -> None:
    service, docker, github, ma, store = make_service(
        tmp_path, ma_url="http://ma.test", ma_token="good"
    )
    await service.refresh_environment()
    assert service.runtime.ma_verified is True
    assert store.load_settings().ma_verified_fingerprint

    ma.auth_error = True
    view = await service.update_settings(SettingsUpdate(ma_token="bad-token"), "tester")
    assert view.ma_token_set is True
    status = await service.status()
    assert status["music_assistant"]["mode"] == "auth_error"
    assert status["music_assistant"]["auth_error"] is True
    assert service.runtime.ma_verified is False
    assert store.load_settings().ma_verified_fingerprint == ""

    # Basic mode still installs; a broken token must not cause a rollback loop.
    add_release(github)
    result = await service.install(
        InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN), "tester"
    )
    assert result["sync"].action == "applied"
    assert result["sync"].restarted is True
    assert DOMAIN in docker.managed
    assert service.provider_view(DOMAIN).status == "installed"


async def test_verified_mode_defers_when_playback_state_is_unknown(env) -> None:
    add_release(env.github)
    env.ma.playback_error = True

    result = await env.service.install(
        InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN), "tester"
    )
    assert result["sync"].action == "deferred_api"
    assert DOMAIN not in env.docker.managed
    assert env.service.provider_view(DOMAIN).status == "pending"

    env.ma.playback_error = False
    synced = await env.service.auto_reconcile()
    assert synced.action == "applied"
    assert DOMAIN in env.docker.managed


async def test_forced_apply_ignores_unknown_playback_state(env) -> None:
    add_release(env.github)
    env.ma.playback_error = True
    await env.service.install(
        InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN), "tester"
    )
    assert DOMAIN not in env.docker.managed

    # With playback unknown but manifests still reachable, a forced sync applies.
    forced = await env.service.sync(force=True, actor="tester")
    assert forced.action == "applied"
    assert DOMAIN in env.docker.managed


async def test_update_rolls_back_when_configured_instance_fails_to_load(env) -> None:
    env.ma.configured_domains.add(DOMAIN)
    add_branch(env.github, C1, "v1")
    await env.service.install(
        InstallRequest(repository=REPO, ref_type="branch", ref="main", domain=DOMAIN), "tester"
    )
    old_hash = env.service.provider_view(DOMAIN).applied_hash
    tarball_v2 = add_branch(env.github, C2, "v2")
    new_hash = extract_providers(tarball_v2)[0].package_hash
    # The module imports and the manifest registers, but the instance errors.
    env.docker.broken_config_hashes.add(new_hash)
    env.service.settings.health_timeout_seconds = 1

    result = await env.service.update_provider(DOMAIN, "tester")

    assert result["sync"].action == "error"
    view = env.service.provider_view(DOMAIN)
    assert view.applied_hash == old_hash
    assert view.failed_hash == new_hash
    assert view.last_error and "failed to load" in view.last_error
    assert env.docker.managed[DOMAIN][0] == old_hash
    assert "restored" in result["sync"].message


async def test_update_refreshes_provider_metadata(env) -> None:
    add_branch(env.github, C1, "v1", name="Old Name", requirements=["requests>=2"])
    await env.service.install(
        InstallRequest(repository=REPO, ref_type="branch", ref="main", domain=DOMAIN), "tester"
    )
    assert env.service.provider_view(DOMAIN).name == "Old Name"
    assert env.service.provider_view(DOMAIN).requirements == ["requests>=2"]

    add_branch(env.github, C2, "v2", name="New Name", requirements=["httpx>=0.27", "tenacity>=9"])
    updated = await env.service.update_provider(DOMAIN, "tester")

    view = updated["provider"]
    assert view.name == "New Name"
    assert view.description == "A test provider"
    assert view.requirements == ["httpx>=0.27", "tenacity>=9"]
    assert view.status == "installed"


async def test_check_all_marks_failed_checks(env) -> None:
    add_branch(env.github, C1, "v1")
    await env.service.install(
        InstallRequest(repository=REPO, ref_type="branch", ref="main", domain=DOMAIN), "tester"
    )
    # New commit exists on GitHub but its tarball cannot be downloaded.
    env.github.branches[REPO]["main"] = (C2, f"main@{C2[:7]}")

    results = await env.service.check_all_updates("tester")

    assert len(results) == 1
    assert results[0].error is True
    assert results[0].update_available is False
    assert "simulated download failure" in results[0].message
