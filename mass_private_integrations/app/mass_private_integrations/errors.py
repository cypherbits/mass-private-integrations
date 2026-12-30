"""Domain errors and their HTTP mapping."""

from __future__ import annotations


class AppError(Exception):
    """An error that can be shown to the user."""

    def __init__(self, message: str, *, status_code: int = 400, code: str = "error") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class NotFoundError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404, code="not_found")


class ConflictError(AppError):
    def __init__(self, message: str, *, code: str = "conflict") -> None:
        super().__init__(message, status_code=409, code=code)


class GitHubError(Exception):
    """GitHub could not answer a request."""


class GitHubAuthError(GitHubError):
    """The token is invalid or lacks the required permission."""


class GitHubNotFoundError(GitHubError):
    """The repository, release or ref does not exist."""


class GitHubRateLimitError(GitHubError):
    """GitHub refused the request because of a rate limit."""

    def __init__(self, message: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class ArchiveError(Exception):
    """A downloaded archive is invalid or contains no installable provider."""


class DockerError(Exception):
    """Docker or the Music Assistant container could not complete an operation."""


class DockerUnavailableError(DockerError):
    """The Docker socket is missing or unreachable."""


class UnmanagedProviderError(DockerError):
    """The container helper refused to touch an entry without an ownership marker."""


class MusicAssistantError(Exception):
    """The Music Assistant API could not complete a command."""


class MusicAssistantAuthError(MusicAssistantError):
    """Music Assistant rejected the token or it lacks administrator permissions."""
