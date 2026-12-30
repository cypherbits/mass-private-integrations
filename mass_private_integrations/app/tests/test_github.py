"""GitHub client and repository parsing."""

from __future__ import annotations

import httpx
import pytest

from mass_private_integrations.errors import (
    AppError,
    GitHubAuthError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from mass_private_integrations.github import GitHubClient
from mass_private_integrations.util import parse_repository

COMMIT = "1234567890abcdef1234567890abcdef12345678"


def make_github(handler) -> GitHubClient:
    return GitHubClient("secret", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("owner/repo", "owner/repo"),
        ("https://github.com/owner/repo", "owner/repo"),
        ("https://github.com/owner/repo/", "owner/repo"),
        ("https://github.com/owner/repo.git", "owner/repo"),
        ("git@github.com:owner/repo.git", "owner/repo"),
    ],
)
def test_parse_repository(raw: str, expected: str) -> None:
    assert parse_repository(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "https://gitlab.com/a/b", "owner", "a/b/c", "https://github.com/owner/repo/issues"]
)
def test_parse_repository_rejects_other_inputs(raw: str) -> None:
    with pytest.raises(AppError):
        parse_repository(raw)


async def test_resolve_latest_release() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer secret"
        if request.url.path == "/repos/owner/repo/releases/latest":
            return httpx.Response(200, json={"tag_name": "v1.2.3"})
        if request.url.path == "/repos/owner/repo/commits/v1.2.3":
            return httpx.Response(200, json={"sha": COMMIT})
        raise AssertionError(request.url.path)

    client = make_github(handler)
    source = await client.resolve_source("owner/repo", "release", None)
    assert source.commit_sha == COMMIT
    assert source.version_label == "v1.2.3"
    await client.aclose()


async def test_resolve_default_branch() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repos/owner/repo":
            return httpx.Response(200, json={"default_branch": "trunk"})
        if request.url.path == "/repos/owner/repo/commits/trunk":
            return httpx.Response(200, json={"sha": COMMIT})
        raise AssertionError(request.url.path)

    client = make_github(handler)
    source = await client.resolve_source("owner/repo", "branch", None)
    assert source.ref == "trunk"
    assert source.version_label == f"trunk@{COMMIT[:7]}"
    await client.aclose()


async def test_resolve_commit_validates_and_resolves() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"sha": COMMIT})

    client = make_github(handler)
    source = await client.resolve_source("owner/repo", "commit", "1234567")
    assert source.commit_sha == COMMIT
    with pytest.raises(AppError):
        await client.resolve_source("owner/repo", "commit", "not-a-sha")
    await client.aclose()


async def test_download_tarball_uses_token_and_follows_redirect() -> None:
    payload = b"tar-bytes"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.github.com":
            assert request.headers["authorization"] == "Bearer secret"
            return httpx.Response(302, headers={"Location": "https://codeload.example/tarball"})
        return httpx.Response(200, content=payload)

    client = make_github(handler)
    assert await client.download_tarball("owner/repo", COMMIT) == payload
    await client.aclose()


async def test_download_limit(monkeypatch) -> None:
    from mass_private_integrations import github

    monkeypatch.setattr(github, "MAX_TARBALL_BYTES", 5)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"123456")

    client = make_github(handler)
    with pytest.raises(github.GitHubError, match="32 MiB"):
        await client.download_tarball("owner/repo", COMMIT)
    await client.aclose()


async def test_error_mapping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/user":
            return httpx.Response(401, json={"message": "Bad credentials"})
        if request.url.path == "/repos/owner/missing":
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(
            403,
            headers={"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "9999999999"},
            json={"message": "API rate limit exceeded"},
        )

    client = make_github(handler)
    with pytest.raises(GitHubAuthError):
        await client.test_credentials()
    with pytest.raises(GitHubNotFoundError):
        await client.get_repo("owner/missing")
    with pytest.raises(GitHubRateLimitError) as err:
        await client.download_tarball("owner/repo", COMMIT)
    assert err.value.retry_after is not None
    await client.aclose()
