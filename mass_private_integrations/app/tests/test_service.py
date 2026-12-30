"""End-to-end service behavior with in-memory Docker, Music Assistant and GitHub."""

from __future__ import annotations

import pytest

from mass_private_integrations.archive import extract_providers
from mass_private_integrations.errors import ConflictError
from mass_private_integrations.models import InstallRequest, SourceRequest
from tests.helpers import provider_tarball

REPO = "owner/repo"
C1 = "1" * 40
C2 = "2" * 40
C3 = "3" * 40
DOMAIN = "sample_music"


def add_release(env, tag: str = "v1.0.0", commit: str = C1, marker: str = "v1") -> bytes:
    tarball = provider_tarball(
        DOMAIN, marker=marker, version=tag.lstrip("v"), top=f"repo-{commit[:7]}"
    )
    env.github.add_release(REPO, tag, commit, tarball)
    return tarball


def add_branch(
    env, branch: str = "main", commit: str = C1, marker: str = "v1", default: bool = True
) -> bytes:
    tarball = provider_tarball(DOMAIN, marker=marker, top=f"repo-{commit[:7]}")
    env.github.add_branch(REPO, branch, commit, tarball, default=default)
    return tarball


def request_for_release() -> InstallRequest:
    return InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN)


async def test_install_applies_and_reports_installed(env) -> None:
    add_release(env)
    result = await env.service.install(request_for_release(), "tester")
    assert result["sync"].action == "applied"
    assert result["sync"].restarted is True
    assert result["sync"].changed == [DOMAIN]
    assert result["provider"].status == "installed"
    assert env.docker.restart_count == 1
    package_hash, _files = env.docker.managed[DOMAIN]
    assert result["provider"].applied_hash == package_hash == result["provider"].target_hash
    assert await env.ma.get_manifests()
    activity = env.service.get_activity()
    assert activity[0].actor == "tester"
    assert activity[0].status == "ok"


async def test_second_sync_is_a_noop(env) -> None:
    add_release(env)
    await env.service.install(request_for_release(), "tester")
    result = await env.service.sync(force=False, actor="tester")
    assert result.action == "noop"
    assert result.restarted is False
    assert env.docker.restart_count == 1


async def test_recreated_container_is_resynced(env) -> None:
    add_release(env)
    await env.service.install(request_for_release(), "tester")
    env.docker.recreate_container()
    result = await env.service.sync(force=False, actor="reconciler")
    assert result.action == "applied"
    assert DOMAIN in env.docker.managed
    assert env.docker.restart_count == 2
    view = env.service.provider_view(DOMAIN)
    assert view.status == "installed"


async def test_playback_defers_restart_until_forced(env) -> None:
    add_release(env)
    env.ma.playing = True
    result = await env.service.install(request_for_release(), "tester")
    assert result["sync"].action == "deferred_playback"
    assert DOMAIN not in env.docker.managed
    assert env.docker.restart_count == 0
    assert result["provider"].status == "pending"

    forced = await env.service.sync(force=True, actor="tester")
    assert forced.action == "applied"
    assert DOMAIN in env.docker.managed
    assert env.service.provider_view(DOMAIN).status == "installed"


async def test_install_requires_running_container(env) -> None:
    add_release(env)
    assert env.docker.container is not None
    env.docker.container = env.docker.container.__class__(
        id=env.docker.container.id,
        name=env.docker.container.name,
        image=env.docker.container.image,
        running=False,
        status="exited",
    )
    with pytest.raises(ConflictError, match="not running"):
        await env.service.install(request_for_release(), "tester")


async def test_inspect_devices_available_providers_without_installing(env) -> None:
    files = provider_tarball("alpha", top="repo-x")
    env.github.add_release(REPO, "v1.0.0", C1, files)
    response = await env.service.inspect_source(
        SourceRequest(repository=f"https://github.com/{REPO}", ref_type="release")
    )
    assert len(response.providers) == 1
    assert response.providers[0].domain == "alpha"
    assert env.docker.managed == {}


async def test_branch_update_check_and_update(env) -> None:
    add_branch(env, commit=C1, marker="v1")
    installed = await env.service.install(
        InstallRequest(repository=REPO, ref_type="branch", ref="main", domain=DOMAIN), "tester"
    )
    assert installed["provider"].status == "installed"
    tarball_v2 = add_branch(env, commit=C2, marker="v2")
    new_hash = extract_providers(tarball_v2)[0].package_hash

    check = await env.service.check_update(DOMAIN, "tester")
    assert check.update_available is True
    assert env.service.provider_view(DOMAIN).update is not None
    assert env.docker.restart_count == 1

    updated = await env.service.update_provider(DOMAIN, "tester")
    assert updated["sync"].action == "applied"
    assert updated["provider"].applied_hash == new_hash
    assert updated["provider"].failed_hash is None
    assert updated["provider"].status == "installed"
    assert env.docker.restart_count == 2


async def test_failed_update_rolls_back_and_quarantines(env) -> None:
    add_branch(env, commit=C1, marker="v1")
    await env.service.install(
        InstallRequest(repository=REPO, ref_type="branch", ref="main", domain=DOMAIN), "tester"
    )
    old_hash = env.service.provider_view(DOMAIN).applied_hash
    tarball_v2 = add_branch(env, commit=C2, marker="v2")
    new_hash = extract_providers(tarball_v2)[0].package_hash
    env.docker.broken_hashes.add(new_hash)
    env.service.settings.health_timeout_seconds = 1

    result = await env.service.update_provider(DOMAIN, "tester")
    assert result["sync"].action == "error"
    view = env.service.provider_view(DOMAIN)
    assert view.applied_hash == old_hash
    assert view.target_hash == old_hash
    assert view.failed_hash == new_hash
    assert view.status == "attention"
    assert env.docker.managed[DOMAIN][0] == old_hash
    assert "restored" in result["sync"].message
    assert env.docker.restart_count == 3  # install + failed update + rollback

    # The same version is not offered again automatically.
    check = await env.service.check_update(DOMAIN, "tester")
    assert check.update_available is False
    assert "quarantined" in check.message

    # Once fixed upstream, an explicit retry installs the new version.
    env.docker.broken_hashes.discard(new_hash)
    retried = await env.service.update_provider(DOMAIN, "tester", force=True)
    assert retried["sync"].action == "applied"
    view = env.service.provider_view(DOMAIN)
    assert view.applied_hash == new_hash
    assert view.failed_hash is None
    assert view.status == "installed"


async def test_failed_new_install_is_rolled_back_without_leaving_a_record(env) -> None:
    tarball = add_release(env)
    broken_hash = extract_providers(tarball)[0].package_hash
    env.docker.broken_hashes.add(broken_hash)
    env.service.settings.health_timeout_seconds = 1

    result = await env.service.install(request_for_release(), "tester")
    assert result["sync"].action == "error"
    assert result["provider"] is None
    assert DOMAIN not in env.docker.managed
    assert DOMAIN not in env.service.state.providers
    assert env.service.packages.path(DOMAIN, broken_hash).exists() is False


async def test_removal_failure_restores_previous_provider(env) -> None:
    add_release(env)
    await env.service.install(request_for_release(), "tester")
    env.docker.restart_errors_remaining = 1

    result = await env.service.remove(DOMAIN, "tester")
    assert result["sync"].action == "error"
    assert DOMAIN in env.docker.managed
    view = env.service.provider_view(DOMAIN)
    assert view.removing is False
    assert view.applied_hash == view.target_hash
    assert view.last_error
    assert view.status == "attention"


async def test_removal_is_deferred_during_playback(env) -> None:
    add_release(env)
    await env.service.install(request_for_release(), "tester")
    env.ma.playing = True
    result = await env.service.remove(DOMAIN, "tester")
    assert result["sync"].action == "deferred_playback"
    assert DOMAIN in env.docker.managed
    assert env.service.provider_view(DOMAIN).status == "removing"

    env.ma.playing = False
    forced = await env.service.sync(force=True, actor="tester")
    assert forced.action == "applied"
    assert DOMAIN not in env.docker.managed
    assert DOMAIN not in env.service.state.providers


async def test_container_foreign_provider_is_never_overwritten(env) -> None:
    add_release(env)
    env.docker.existing.add(DOMAIN)
    with pytest.raises(ConflictError, match="not installed by this add-on"):
        await env.service.install(request_for_release(), "tester")
    assert DOMAIN not in env.docker.managed
    assert env.docker.existing == {DOMAIN}


async def test_existing_folder_requires_explicit_override(env) -> None:
    add_release(env)
    env.docker.existing.add(DOMAIN)

    with pytest.raises(ConflictError) as excinfo:
        await env.service.install(request_for_release(), "tester")
    assert excinfo.value.code == "folder_exists"
    assert DOMAIN in env.docker.existing

    result = await env.service.install(
        InstallRequest(repository=REPO, ref_type="release", domain=DOMAIN, override=True),
        "tester",
    )
    assert result["sync"].action == "applied"
    assert result["provider"].status == "installed"
    assert result["provider"].override_unmanaged is False
    assert DOMAIN in env.docker.managed
    assert DOMAIN not in env.docker.existing


async def test_late_unmanaged_conflict_returns_folder_exists_without_record(env) -> None:
    add_release(env)
    # The inspect step passes, then a foreign entry appears before the helper runs.
    env.docker.foreign_on_apply.add(DOMAIN)

    with pytest.raises(ConflictError) as excinfo:
        await env.service.install(request_for_release(), "tester")

    assert excinfo.value.code == "folder_exists"
    assert DOMAIN in env.docker.existing
    assert DOMAIN not in env.docker.managed
    assert DOMAIN not in env.service.state.providers


async def test_old_failed_install_ghost_is_cleaned_on_reconcile(env) -> None:
    from mass_private_integrations.models import ProviderRecord, SourceInfo

    env.service.state.providers[DOMAIN] = ProviderRecord(
        domain=DOMAIN,
        name="Ghost",
        provider_type="music",
        source=SourceInfo(
            repository=REPO, ref_type="release", commit_sha="a" * 40, version_label="v0"
        ),
        failed_hash="deadbeef",
        last_error="old failure",
    )
    env.service._save_state()

    result = await env.service.sync(force=False, actor="tester")

    assert result.action == "noop"
    assert DOMAIN not in env.service.state.providers


async def test_native_community_provider_collision_is_refused(env) -> None:
    add_release(env)
    env.docker.native.add(DOMAIN)
    with pytest.raises(ConflictError, match="already installed"):
        await env.service.install(request_for_release(), "tester")


async def test_duplicate_managed_provider_is_refused(env) -> None:
    add_release(env)
    await env.service.install(request_for_release(), "tester")
    with pytest.raises(ConflictError, match="already managed"):
        await env.service.install(request_for_release(), "tester")


async def test_multi_provider_repo_installs_requested_domain(env) -> None:
    from tests.helpers import make_tarball, provider_files

    merged = provider_files("alpha")
    merged.update(provider_files("beta"))
    # provider_tarball's alpha paths are overwritten by merged files; beta is added.
    merged["providers/beta/manifest.json"] = merged.pop("beta/manifest.json")
    merged["providers/beta/__init__.py"] = merged.pop("beta/__init__.py")
    env.github.add_release(REPO, "v1.0.0", C3, make_tarball(merged, top="repo-multi"))
    result = await env.service.install(
        InstallRequest(repository=REPO, ref_type="release", domain="beta"), "tester"
    )
    assert result["sync"].action == "applied"
    assert list(env.docker.managed) == ["beta"]
    assert "alpha" not in env.service.state.providers
