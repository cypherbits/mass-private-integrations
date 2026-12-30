"""Pytest fixtures."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from mass_private_integrations.models import Secrets, Settings
from mass_private_integrations.packages import PackageStore
from mass_private_integrations.service import ManagerService
from mass_private_integrations.store import Store
from tests.helpers import FakeDocker, FakeGitHub, FakeMA


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path / "data")
    store.save_settings(
        Settings(ma_url="http://ma.test", reconcile_interval_seconds=5, health_timeout_seconds=15)
    )
    store.save_secrets(Secrets(github_token="ghp_test", ma_token="ma_test"))
    packages = PackageStore(store.packages_dir)
    docker = FakeDocker()
    github = FakeGitHub()
    fake_ma = FakeMA(docker)
    service = ManagerService(
        store,
        packages,
        github,  # type: ignore[arg-type]
        docker,  # type: ignore[arg-type]
        ma_factory=lambda url, token: fake_ma,  # type: ignore[arg-type,return-value]
    )
    return SimpleNamespace(
        store=store,
        packages=packages,
        docker=docker,
        github=github,
        ma=fake_ma,
        service=service,
    )
