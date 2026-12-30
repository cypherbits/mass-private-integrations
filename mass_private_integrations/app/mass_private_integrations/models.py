"""Pydantic models shared by the service, the store and the API."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

RefType = Literal["release", "branch", "tag", "commit"]
REF_TYPES: tuple[RefType, ...] = ("release", "branch", "tag", "commit")


def validate_ref_type(value: str) -> None:
    """Reject anything that is not one of the supported GitHub ref types."""
    if value not in REF_TYPES:
        raise ValueError(f"Unsupported ref type: {value}")


def utcnow() -> datetime:
    """Return the current time as a timezone-aware UTC value."""
    return datetime.now(UTC)


class SourceInfo(BaseModel):
    """A resolved GitHub source: what was asked for and the exact commit."""

    model_config = ConfigDict(extra="forbid")

    repository: str
    ref_type: RefType
    ref: str | None = None
    commit_sha: str
    version_label: str


class UpdateInfo(BaseModel):
    """A checked update that has not been applied yet."""

    source: SourceInfo
    package_hash: str


class ProviderRecord(BaseModel):
    """Everything the manager knows about one managed provider."""

    domain: str
    name: str
    description: str = ""
    provider_type: str
    manifest_version: str | None = None
    requirements: list[str] = Field(default_factory=list)
    source: SourceInfo
    target_hash: str | None = None
    applied_hash: str | None = None
    last_good_hash: str | None = None
    last_good_source: SourceInfo | None = None
    failed_hash: str | None = None
    update: UpdateInfo | None = None
    removing: bool = False
    # Set for a first install that explicitly replaces an unmanaged folder.
    override_unmanaged: bool = False
    last_error: str | None = None
    consecutive_failures: int = 0
    retry_after: datetime | None = None
    installed_at: datetime | None = None
    updated_at: datetime = Field(default_factory=utcnow)


class State(BaseModel):
    """Persistent managed-provider state."""

    schema_version: int = 1
    providers: dict[str, ProviderRecord] = Field(default_factory=dict)


class Settings(BaseModel):
    """Non-secret add-on settings."""

    ma_url: str = ""
    ma_container: str = "auto"
    auto_check_updates: bool = False
    auto_check_interval_hours: float = Field(default=6.0, ge=1, le=168)
    auto_apply_updates: bool = False
    reconcile_interval_seconds: int = Field(default=15, ge=5, le=300)
    health_timeout_seconds: int = Field(default=60, ge=15, le=300)
    # Non-secret hash of the URL + token pair that passed an authenticated check.
    # It lets verified mode survive an add-on restart while MA is still starting.
    ma_verified_fingerprint: str = ""

    @field_validator("ma_url")
    @classmethod
    def _clean_ma_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("Music Assistant URL must start with http:// or https://")
        return value


class Secrets(BaseModel):
    """Secrets kept in a separate, owner-only file."""

    github_token: str = ""
    ma_token: str = ""


class ActivityEntry(BaseModel):
    """One entry in the activity log."""

    id: str
    timestamp: datetime = Field(default_factory=utcnow)
    action: str
    target: str | None = None
    status: Literal["ok", "error", "info"] = "info"
    message: str
    actor: str | None = None


class SourceRequest(BaseModel):
    """A repository and the ref the user wants to follow."""

    repository: str = Field(min_length=1, max_length=300)
    ref_type: RefType = "release"
    ref: str | None = Field(default=None, max_length=200)

    @field_validator("ref")
    @classmethod
    def _clean_ref(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class InstallRequest(SourceRequest):
    """Install one discovered provider from a source."""

    domain: str = Field(min_length=1, max_length=64)
    override: bool = False


class InspectResponse(BaseModel):
    """Resolved source and the providers it contains."""

    source: SourceInfo
    providers: list[ProviderCandidateInfo]


class ProviderCandidateInfo(BaseModel):
    """A provider found in a repository archive."""

    domain: str
    name: str
    description: str = ""
    provider_type: str
    manifest_version: str | None = None
    requirements: list[str] = Field(default_factory=list)
    package_hash: str


class SyncResult(BaseModel):
    """Outcome of one reconciliation attempt."""

    action: Literal[
        "noop", "applied", "deferred_playback", "deferred_api", "deferred_stopped", "error"
    ]
    message: str
    restarted: bool = False
    changed: list[str] = Field(default_factory=list)
    code: str | None = None


class GitHubRepoInfo(BaseModel):
    """A repository visible to the configured token."""

    full_name: str
    description: str | None = None
    private: bool = False
    archived: bool = False
    fork: bool = False
    default_branch: str | None = None
    updated_at: str | None = None


class SettingsUpdate(BaseModel):
    """Partial settings update, with write-only token fields."""

    ma_url: str | None = None
    ma_container: str | None = None
    auto_check_updates: bool | None = None
    auto_check_interval_hours: float | None = Field(default=None, ge=1, le=168)
    auto_apply_updates: bool | None = None
    reconcile_interval_seconds: int | None = Field(default=None, ge=5, le=300)
    health_timeout_seconds: int | None = Field(default=None, ge=15, le=300)
    github_token: str | None = None
    clear_github_token: bool = False
    ma_token: str | None = None
    clear_ma_token: bool = False


class SettingsView(BaseModel):
    """Settings as returned to the browser. Tokens are never included."""

    ma_url: str
    ma_container: str
    auto_check_updates: bool
    auto_check_interval_hours: float
    auto_apply_updates: bool
    reconcile_interval_seconds: int
    health_timeout_seconds: int
    github_token_set: bool
    ma_token_set: bool


class ConnectionTestRequest(BaseModel):
    """Optional unsaved values for a connection test."""

    url: str | None = None
    token: str | None = None


class ProviderView(ProviderRecord):
    """Provider record enriched with its computed display status."""

    status: Literal["installed", "pending", "removing", "quarantined", "failed", "attention"] = (
        "installed"
    )
    actual_hash: str | None = None


class UpdateCheckResult(BaseModel):
    """Result of checking one provider for a new version."""

    domain: str
    update_available: bool
    message: str
    error: bool = False


class SyncRequest(BaseModel):
    """Manual sync options."""

    force: bool = False


class DeleteRequest(BaseModel):
    """Unused placeholder so DELETE bodies stay optional in clients."""


class ProviderStatus(StrEnum):
    """Display status values for managed providers."""

    INSTALLED = "installed"
    PENDING = "pending"
    REMOVING = "removing"
    QUARANTINED = "quarantined"
    FAILED = "failed"
    ATTENTION = "attention"
