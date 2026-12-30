"""HTTP API, ingress guard and secret handling."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from mass_private_integrations.main import create_app
from tests.helpers import provider_tarball

REPO = "owner/repo"
COMMIT = "a" * 40
HEADERS = {"X-Remote-User-Id": "user-1", "X-Remote-User-Name": "alice"}


def make_client(env, tmp_path, *, require_ingress: bool = True) -> TestClient:
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>MASS Private Integrations</html>", encoding="utf-8")
    app = create_app(
        env.service,
        static_dir=static,
        require_ingress=require_ingress,
        start_background=False,
    )
    return TestClient(app)


def test_ingress_identity_is_required_for_api(env, tmp_path) -> None:
    with make_client(env, tmp_path) as client:
        assert client.get("/api/status").status_code == 403
        assert client.get("/healthz").status_code == 200
        response = client.get("/api/status", headers=HEADERS)
        assert response.status_code == 200
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "default-src 'self'" in response.headers["content-security-policy"]


def test_frontend_is_served_at_root(env, tmp_path) -> None:
    with make_client(env, tmp_path) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "MASS Private Integrations" in response.text
        assert response.headers["cache-control"] == "no-cache"


def test_settings_never_return_or_log_tokens(env, tmp_path) -> None:
    with make_client(env, tmp_path) as client:
        response = client.put(
            "/api/settings",
            headers=HEADERS,
            json={"github_token": "ghp_supersecret", "ma_token": "ma_supersecret"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["github_token_set"] is True
        assert data["ma_token_set"] is True
        assert "token" not in {key for key in data if key.endswith("_token")}
        assert "supersecret" not in response.text
        assert env.store.load_secrets().github_token == "ghp_supersecret"

        settings = client.get("/api/settings", headers=HEADERS)
        assert "supersecret" not in settings.text
        activity = client.get("/api/activity", headers=HEADERS)
        assert "supersecret" not in activity.text


def test_inspect_install_status_and_remove_flow(env, tmp_path) -> None:
    env.github.add_release(REPO, "v1.0.0", COMMIT, provider_tarball("demo_music", top="repo-a"))
    with make_client(env, tmp_path) as client:
        inspect = client.post(
            "/api/providers/inspect",
            headers=HEADERS,
            json={"repository": "https://github.com/owner/repo", "ref_type": "release"},
        )
        assert inspect.status_code == 200, inspect.text
        payload = inspect.json()
        assert payload["source"]["version_label"] == "v1.0.0"
        assert [item["domain"] for item in payload["providers"]] == ["demo_music"]

        install = client.post(
            "/api/providers/install",
            headers=HEADERS,
            json={
                "repository": "owner/repo",
                "ref_type": "release",
                "domain": "demo_music",
            },
        )
        assert install.status_code == 200, install.text
        assert install.json()["provider"]["status"] == "installed"

        providers = client.get("/api/providers", headers=HEADERS).json()
        assert len(providers) == 1
        assert providers[0]["domain"] == "demo_music"

        status = client.get("/api/status", headers=HEADERS).json()
        assert status["providers"]["managed"] == 1
        assert status["providers"]["installed"] == 1
        assert status["pending_changes"] is False
        assert status["container"]["running"] is True

        remove = client.post("/api/providers/demo_music/remove", headers=HEADERS)
        assert remove.status_code == 200, remove.text
        assert remove.json()["provider"] is None
        assert client.get("/api/providers", headers=HEADERS).json() == []

        activity = client.get("/api/activity", headers=HEADERS).json()
        assert activity[0]["actor"] == "alice"


def test_install_override_returns_folder_exists_then_replaces(env, tmp_path) -> None:
    env.github.add_release(REPO, "v1.0.0", COMMIT, provider_tarball("demo_music", top="repo-a"))
    env.docker.existing.add("demo_music")
    payload = {"repository": REPO, "ref_type": "release", "domain": "demo_music"}
    with make_client(env, tmp_path) as client:
        conflict = client.post("/api/providers/install", headers=HEADERS, json=payload)
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "folder_exists"
        assert "override" in conflict.json()["detail"].lower()

        installed = client.post(
            "/api/providers/install",
            headers=HEADERS,
            json={**payload, "override": True},
        )
        assert installed.status_code == 200, installed.text
        assert installed.json()["provider"]["status"] == "installed"
        assert "demo_music" in env.docker.managed
        assert "demo_music" not in env.docker.existing


def test_validation_errors_are_plain_strings(env, tmp_path) -> None:
    with make_client(env, tmp_path) as client:
        response = client.put(
            "/api/settings", headers=HEADERS, json={"auto_check_interval_hours": 0}
        )
        assert response.status_code == 422
        payload = response.json()
        assert isinstance(payload["detail"], str)
        assert "auto_check_interval_hours" in payload["detail"]
        assert payload["code"] == "validation_error"


def test_addon_mode_refuses_to_start_without_frontend_assets(env, tmp_path) -> None:
    missing = tmp_path / "missing-static"
    app = create_app(
        env.service,
        static_dir=missing,
        require_ingress=True,
        start_background=False,
    )
    with pytest.raises(RuntimeError, match="Frontend assets are missing"), TestClient(app):
        pass


def test_api_errors_are_user_friendly(env, tmp_path) -> None:
    with make_client(env, tmp_path) as client:
        response = client.post(
            "/api/providers/install",
            headers=HEADERS,
            json={"repository": "not a repo", "ref_type": "release", "domain": "demo"},
        )
        assert response.status_code == 400
        assert response.json()["code"] == "error"

        missing = client.get("/api/providers/nope", headers=HEADERS)
        assert missing.status_code == 404
        assert missing.json()["code"] == "not_found"

        env.docker.available = False
        sync = client.post("/api/sync", headers=HEADERS, json={"force": False})
        assert sync.status_code == 200
        assert sync.json()["action"] == "error"
