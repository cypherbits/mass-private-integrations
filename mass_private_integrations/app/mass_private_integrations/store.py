"""Small atomic JSON stores for settings, secrets, state and activity."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from .models import ActivityEntry, Secrets, Settings, State, utcnow

_LOGGER = logging.getLogger(__name__)
MAX_ACTIVITY_ENTRIES = 250

T = TypeVar("T", bound=BaseModel)


class Store:
    """Owns every file below the add-on data directory."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.packages_dir = data_dir / "packages"
        self.staging_dir = data_dir / "staging"
        self._settings_path = data_dir / "settings.json"
        self._secrets_path = data_dir / "secrets.json"
        self._state_path = data_dir / "state.json"
        self._activity_path = data_dir / "activity.json"
        with contextlib.suppress(OSError):
            os.chmod(self.data_dir, 0o700)

    @staticmethod
    def _atomic_write(path: Path, payload: Any, *, private: bool = False) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            if private:
                with contextlib.suppress(OSError):
                    os.chmod(temporary, 0o600)
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)

    def _read_json(self, path: Path, default: Any) -> Any:
        if not path.is_file():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            backup = path.with_name(f"{path.name}.corrupt-{int(utcnow().timestamp())}")
            _LOGGER.error("Could not read %s (%s); keeping a copy at %s", path, err, backup)
            with contextlib.suppress(OSError):
                os.replace(path, backup)
            return default

    def load_settings(self) -> Settings:
        raw = self._read_json(self._settings_path, {})
        try:
            return Settings.model_validate(raw)
        except Exception:  # noqa: BLE001 - corrupt settings fall back to defaults
            _LOGGER.exception("Invalid settings file; using defaults")
            return Settings()

    def save_settings(self, settings: Settings) -> None:
        self._atomic_write(self._settings_path, settings.model_dump(mode="json"))

    def load_secrets(self) -> Secrets:
        raw = self._read_json(self._secrets_path, {})
        try:
            return Secrets.model_validate(raw)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Invalid secrets file; secrets must be entered again")
            return Secrets()

    def save_secrets(self, secrets: Secrets) -> None:
        self._atomic_write(self._secrets_path, secrets.model_dump(mode="json"), private=True)

    def load_state(self) -> State:
        raw = self._read_json(self._state_path, {"schema_version": 1, "providers": {}})
        try:
            return State.model_validate(raw)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("Invalid state file; keeping a copy and starting empty")
            backup = self._state_path.with_name(f"state.invalid-{int(utcnow().timestamp())}.json")
            with contextlib.suppress(OSError):
                os.replace(self._state_path, backup)
            return State()

    def save_state(self, state: State) -> None:
        self._atomic_write(self._state_path, state.model_dump(mode="json"))

    def load_activity(self) -> list[ActivityEntry]:
        raw = self._read_json(self._activity_path, [])
        entries: list[ActivityEntry] = []
        if isinstance(raw, list):
            for item in raw:
                try:
                    entries.append(ActivityEntry.model_validate(item))
                except Exception:  # noqa: BLE001, S112
                    continue
        return entries

    def append_activity(self, entry: ActivityEntry) -> None:
        entries = self.load_activity()
        entries.insert(0, entry)
        del entries[MAX_ACTIVITY_ENTRIES:]
        self._atomic_write(self._activity_path, [item.model_dump(mode="json") for item in entries])

    @staticmethod
    def new_activity(
        action: str,
        message: str,
        *,
        target: str | None = None,
        status: str = "info",
        actor: str | None = None,
    ) -> ActivityEntry:
        return ActivityEntry(
            id=uuid.uuid4().hex[:12],
            action=action,
            target=target,
            status=status,  # type: ignore[arg-type]
            message=message,
            actor=actor,
        )
