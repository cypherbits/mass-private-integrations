"""Content-addressed storage for validated provider packages."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

from .archive import ProviderPackage
from .errors import ArchiveError
from .util import safe_relative_path


class PackageStore:
    """Stores every installed provider version under packages/<domain>/<hash>."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, domain: str, package_hash: str) -> Path:
        return self.root / domain / package_hash

    def exists(self, domain: str, package_hash: str) -> bool:
        return self.path(domain, package_hash).is_dir()

    def save(self, package: ProviderPackage) -> Path:
        """Persist a package once. Existing identical versions are left untouched."""
        target = self.path(package.domain, package.package_hash)
        if target.is_dir():
            return target
        parent = target.parent
        parent.mkdir(parents=True, exist_ok=True)
        temporary = Path(tempfile.mkdtemp(prefix=".package-", dir=parent))
        try:
            for rel, content in package.files.items():
                try:
                    safe = safe_relative_path(rel)
                except ValueError as err:
                    raise ArchiveError(str(err)) from err
                output = temporary.joinpath(*safe.parts)
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(content)
            try:
                os.replace(temporary, target)
            except OSError:
                # Another process may have saved the same content-addressed folder.
                if not target.is_dir():
                    raise
        finally:
            if temporary.exists():
                shutil.rmtree(temporary, ignore_errors=True)
        return target

    def delete_provider(self, domain: str) -> None:
        folder = self.root / domain
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)

    def prune(self, domain: str, keep_hashes: set[str]) -> None:
        """Delete old package versions for a domain while keeping referenced ones."""
        folder = self.root / domain
        if not folder.is_dir():
            return
        for child in folder.iterdir():
            if child.is_dir() and child.name not in keep_hashes:
                shutil.rmtree(child, ignore_errors=True)
