"""Async GitHub REST client for repositories, refs and tarballs."""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from .errors import (
    GitHubAuthError,
    GitHubError,
    GitHubNotFoundError,
    GitHubRateLimitError,
)
from .models import RefType, SourceInfo, validate_ref_type
from .util import parse_repository, validate_commit

API_BASE = "https://api.github.com"
USER_AGENT = "mass-private-integrations/0.1"
REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=10.0)
DOWNLOAD_TIMEOUT = httpx.Timeout(180.0, connect=10.0)
MAX_TARBALL_BYTES = 32 * 1024 * 1024
MAX_LISTED_REPOSITORIES = 300
LIST_PAGE_SIZE = 100


class GitHubClient:
    """Thin authenticated wrapper around the parts of the GitHub API we need."""

    def __init__(
        self,
        token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._token = token or ""
        self._client = httpx.AsyncClient(
            base_url=API_BASE,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            },
            timeout=REQUEST_TIMEOUT,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def set_token(self, token: str | None) -> None:
        self._token = token or ""

    @property
    def _headers(self) -> dict[str, str]:
        if not self._token:
            return {}
        return {"Authorization": f"Bearer {self._token}"}

    @staticmethod
    def _retry_after(response: httpx.Response) -> int | None:
        header = response.headers.get("Retry-After")
        if header and header.isdigit():
            return int(header)
        if response.headers.get("X-RateLimit-Remaining") == "0":
            reset = response.headers.get("X-RateLimit-Reset")
            if reset and reset.isdigit():
                return max(0, int(reset) - int(time.time()))
        return None

    def _raise_for_status(self, response: httpx.Response, request: str) -> None:
        status = response.status_code
        if status < 400:
            return
        if status == 404:
            raise GitHubNotFoundError(f"GitHub could not find {request}.")
        if status in (403, 429):
            retry_after = self._retry_after(response)
            if status == 429 or retry_after is not None or "rate limit" in response.text.lower():
                raise GitHubRateLimitError(
                    "GitHub rate limit reached. Try again later or configure a token.",
                    retry_after,
                )
            if self._token:
                raise GitHubAuthError(
                    "GitHub refused the token. Check that it can read this repository."
                )
            raise GitHubAuthError(
                "GitHub refused the request. A token may be required for this repository."
            )
        if status in (401,):
            raise GitHubAuthError(
                "GitHub rejected the token. Create a new token and save it again."
            )
        if status == 422:
            raise GitHubNotFoundError(f"GitHub could not resolve {request}.")
        raise GitHubError(f"GitHub answered HTTP {status} for {request}.")

    async def _request_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> Any:
        try:
            response = await self._client.get(path, headers=self._headers, params=params)
        except httpx.HTTPError as err:
            raise GitHubError(f"Could not reach GitHub: {err}") from err
        self._raise_for_status(response, path)
        try:
            return response.json()
        except ValueError as err:
            raise GitHubError("GitHub returned an invalid JSON response.") from err

    async def test_credentials(self) -> dict[str, Any]:
        """Validate the token and return its account information."""
        if not self._token:
            raise GitHubAuthError("No GitHub token is configured.")
        payload = await self._request_json("/user")
        if not isinstance(payload, dict):
            raise GitHubError("GitHub returned an unexpected user payload.")
        return payload

    async def get_repo(self, repository: str) -> dict[str, Any]:
        repo = parse_repository(repository)
        payload = await self._request_json(f"/repos/{repo}")
        if not isinstance(payload, dict):
            raise GitHubError("GitHub returned an unexpected repository payload.")
        return payload

    async def list_repositories(self) -> list[dict[str, Any]]:
        """Return repositories visible to the token, skipping duplicates across pages."""
        if not self._token:
            raise GitHubAuthError("Configure a GitHub token to browse private repositories.")
        repositories: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(1, MAX_LISTED_REPOSITORIES // LIST_PAGE_SIZE + 1):
            payload = await self._request_json(
                "/user/repos",
                params={
                    "per_page": LIST_PAGE_SIZE,
                    "page": page,
                    "sort": "updated",
                    "affiliation": "owner,collaborator,organization_member",
                },
            )
            if not isinstance(payload, list):
                break
            added = 0
            for repository in payload:
                if not isinstance(repository, dict):
                    continue
                full_name = repository.get("full_name")
                if not isinstance(full_name, str):
                    continue
                key = full_name.lower()
                if key in seen:
                    continue
                seen.add(key)
                repositories.append(repository)
                added += 1
            if len(payload) < LIST_PAGE_SIZE or added == 0:
                break
        return repositories

    async def _get_commit(self, repo: str, ref: str) -> str:
        payload = await self._request_json(f"/repos/{repo}/commits/{quote(ref, safe='')}")
        if not isinstance(payload, dict) or not isinstance(payload.get("sha"), str):
            raise GitHubError(f"GitHub returned no commit for {repo}@{ref}.")
        return payload["sha"]

    async def latest_release(self, repository: str) -> dict[str, Any]:
        repo = parse_repository(repository)
        payload = await self._request_json(f"/repos/{repo}/releases/latest")
        if not isinstance(payload, dict) or not isinstance(payload.get("tag_name"), str):
            raise GitHubError(f"GitHub returned no latest release for {repo}.")
        return payload

    async def resolve_source(
        self, repository: str, ref_type: RefType, ref: str | None
    ) -> SourceInfo:
        """Resolve a tracking configuration to an exact commit."""
        validate_ref_type(ref_type)
        repo = parse_repository(repository)
        if ref_type == "release":
            release = await self.latest_release(repo)
            tag = release["tag_name"]
            commit = await self._get_commit(repo, tag)
            return SourceInfo(
                repository=repo,
                ref_type="release",
                ref=None,
                commit_sha=commit,
                version_label=tag,
            )

        branch = (ref or "").strip()
        if ref_type == "branch" and not branch:
            info = await self.get_repo(repo)
            branch = str(info.get("default_branch") or "main")
        if ref_type == "branch":
            commit = await self._get_commit(repo, branch)
            return SourceInfo(
                repository=repo,
                ref_type="branch",
                ref=branch,
                commit_sha=commit,
                version_label=f"{branch}@{commit[:7]}",
            )
        if ref_type == "tag":
            if not branch:
                raise GitHubError("Enter the tag to follow.")
            commit = await self._get_commit(repo, branch)
            return SourceInfo(
                repository=repo,
                ref_type="tag",
                ref=branch,
                commit_sha=commit,
                version_label=branch,
            )
        if ref_type == "commit":
            commit_ref = validate_commit(branch)
            commit = await self._get_commit(repo, commit_ref)
            return SourceInfo(
                repository=repo,
                ref_type="commit",
                ref=commit,
                commit_sha=commit,
                version_label=commit[:7],
            )
        raise GitHubError(f"Unsupported ref type: {ref_type}")

    async def download_tarball(self, repository: str, ref: str) -> bytes:
        """Download a repository tarball, capped so a bad response cannot exhaust memory."""
        repo = parse_repository(repository)
        url = f"/repos/{repo}/tarball/{quote(ref, safe='')}"
        chunks: list[bytes] = []
        size = 0
        try:
            async with self._client.stream(
                "GET",
                url,
                headers=self._headers,
                follow_redirects=True,
                timeout=DOWNLOAD_TIMEOUT,
            ) as response:
                self._raise_for_status(response, f"{repo}@{ref}")
                declared = response.headers.get("Content-Length")
                if declared and declared.isdigit() and int(declared) > MAX_TARBALL_BYTES:
                    raise GitHubError("The repository archive exceeds the 32 MiB download limit.")
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > MAX_TARBALL_BYTES:
                        raise GitHubError(
                            "The repository archive exceeds the 32 MiB download limit."
                        )
                    chunks.append(chunk)
        except httpx.HTTPError as err:
            raise GitHubError(f"Could not download the repository archive: {err}") from err
        if not chunks:
            raise GitHubError("GitHub returned an empty archive.")
        return b"".join(chunks)
