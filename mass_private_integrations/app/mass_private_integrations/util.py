"""Small shared helpers."""

from __future__ import annotations

import re
from pathlib import PurePosixPath

from .errors import AppError

_REPO_PART = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]{0,99})$")
_DOMAIN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_COMMIT = re.compile(r"^[0-9a-fA-F]{7,40}$")


def parse_repository(value: str) -> str:
    """Normalize a GitHub repository URL or owner/repo into owner/repo."""
    raw = value.strip()
    if not raw:
        raise AppError("Enter a GitHub repository URL or owner/repo.")
    if raw.startswith("git@github.com:"):
        raw = raw.split(":", 1)[1]
    elif "://" in raw:
        from urllib.parse import urlparse

        parsed = urlparse(raw)
        if parsed.scheme not in ("http", "https") or parsed.netloc.lower() not in (
            "github.com",
            "www.github.com",
        ):
            raise AppError("Only github.com repositories are supported.")
        raw = parsed.path
    raw = raw.strip("/")
    if raw.endswith(".git"):
        raw = raw[:-4]
    parts = raw.split("/")
    if len(parts) != 2 or not all(_REPO_PART.match(part) for part in parts):
        raise AppError("Repository must look like https://github.com/owner/repo or owner/repo.")
    return f"{parts[0]}/{parts[1]}"


def validate_domain(value: str) -> str:
    """Validate a Music Assistant provider domain."""
    if not _DOMAIN.match(value):
        raise AppError(
            "Provider domains use lowercase letters, digits and underscores, "
            "and start with a letter."
        )
    return value


def validate_commit(value: str) -> str:
    """Validate a short or full commit SHA."""
    if not _COMMIT.match(value):
        raise AppError("A commit must be 7 to 40 hexadecimal characters.")
    return value.lower()


def safe_relative_path(value: str) -> PurePosixPath:
    """Return a normalized relative POSIX path, rejecting traversal and absolute paths."""
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in ("..", "") for part in path.parts):
        raise ValueError(f"Unsafe archive path: {value!r}")
    return path
