"""Safe extraction and discovery of Music Assistant providers in GitHub tarballs."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
import zlib
from dataclasses import dataclass
from pathlib import PurePosixPath

from .errors import ArchiveError
from .util import safe_relative_path

MAX_EXTRACTED_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_MEMBERS = 20_000
MAX_SINGLE_FILE_BYTES = 16 * 1024 * 1024

_DOMAIN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
_REQUIREMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._\-\[\],<>=!~;+* ()]{0,199}$")
_MARKER_NAME = ".mass_private_integrations.json"


@dataclass(frozen=True)
class ProviderPackage:
    """A validated provider folder ready to be saved in the package store."""

    domain: str
    name: str
    description: str
    provider_type: str
    manifest_version: str | None
    requirements: tuple[str, ...]
    package_hash: str
    files: dict[str, bytes]


def _open_archive(data: bytes) -> tuple[tarfile.TarFile, list[tarfile.TarInfo]]:
    try:
        archive = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")  # noqa: SIM115
        members = archive.getmembers()
    except (tarfile.TarError, EOFError, OSError, zlib.error) as err:
        raise ArchiveError(f"Could not read the repository archive: {err}") from err
    if len(members) > MAX_ARCHIVE_MEMBERS:
        raise ArchiveError("The repository archive contains too many entries.")
    return archive, members


def _read_files(data: bytes) -> dict[str, bytes]:
    archive, members = _open_archive(data)
    files: dict[str, bytes] = {}
    total = 0
    top_dirs: set[str] = set()
    with archive:
        for member in members:
            name = member.name.strip("/")
            if not name:
                continue
            try:
                path = safe_relative_path(name)
            except ValueError as err:
                raise ArchiveError(str(err)) from err
            top_dirs.add(path.parts[0])
            if len(path.parts) < 2:
                if member.isfile():
                    raise ArchiveError("The repository archive has no root folder.")
                continue
            if member.isdir():
                continue
            if member.issym() or member.islnk():
                # Symlinks are never extracted into the provider package.
                continue
            if not member.isfile():
                continue
            if member.size > MAX_SINGLE_FILE_BYTES:
                raise ArchiveError(f"The file {path} exceeds the 16 MiB per-file limit.")
            total += member.size
            if total > MAX_EXTRACTED_BYTES:
                raise ArchiveError("The repository archive expands beyond the 64 MiB limit.")
            stream = archive.extractfile(member)
            if stream is None:
                continue
            content = stream.read(MAX_SINGLE_FILE_BYTES + 1)
            if len(content) > MAX_SINGLE_FILE_BYTES:
                raise ArchiveError(f"The file {path} exceeds the 16 MiB per-file limit.")
            rel = PurePosixPath(*path.parts[1:])
            files[rel.as_posix()] = content
    if len(top_dirs) != 1:
        raise ArchiveError("The repository archive does not have a single root folder.")
    return files


def _validate_manifest(raw: bytes, folder: str) -> dict:
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as err:
        raise ArchiveError(f"{folder}/manifest.json is not valid JSON: {err}") from err
    if not isinstance(manifest, dict):
        raise ArchiveError(f"{folder}/manifest.json must contain a JSON object.")

    domain = manifest.get("domain")
    if not isinstance(domain, str) or not _DOMAIN.match(domain):
        raise ArchiveError(f"{folder}/manifest.json has an invalid or missing domain.")
    if folder != "provider" and folder != domain:
        raise ArchiveError(f"The folder {folder!r} does not match its provider domain {domain!r}.")

    name = manifest.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ArchiveError(f"{domain}: manifest.json has no name.")
    provider_type = manifest.get("type")
    if not isinstance(provider_type, str) or not _TYPE.match(provider_type):
        raise ArchiveError(f"{domain}: manifest.json has an invalid or missing type.")
    description = manifest.get("description") or ""
    if not isinstance(description, str):
        raise ArchiveError(f"{domain}: description must be a string.")
    version = manifest.get("version")
    if version is not None and not isinstance(version, str):
        raise ArchiveError(f"{domain}: version must be a string when present.")
    requirements_raw = manifest.get("requirements") or []
    if not isinstance(requirements_raw, list) or not all(
        isinstance(item, str) for item in requirements_raw
    ):
        raise ArchiveError(f"{domain}: requirements must be a list of strings.")
    requirements: list[str] = []
    for requirement in requirements_raw:
        cleaned = requirement.strip()
        if (
            not _REQUIREMENT.match(cleaned)
            or "://" in cleaned
            or " @ " in cleaned
            or cleaned.startswith(("-", ".", "/", "\\"))
        ):
            raise ArchiveError(
                f"{domain}: requirement {requirement!r} is not a plain package requirement. "
                "URL and path requirements are refused."
            )
        requirements.append(cleaned)

    return {
        "domain": domain,
        "name": name.strip(),
        "description": description.strip(),
        "type": provider_type,
        "version": version,
        "requirements": requirements,
    }


def _hash_files(files: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(files[path])
        digest.update(b"\0")
    return digest.hexdigest()


def extract_providers(data: bytes) -> list[ProviderPackage]:
    """Find and validate every provider folder in a GitHub repository tarball.

    Supported layouts match Music Assistant's community catalog:
    ``<domain>/manifest.json``, ``providers/<domain>/manifest.json`` and
    ``provider/manifest.json``.
    """
    files = _read_files(data)
    manifests = sorted(
        path for path in files if path == "manifest.json" or path.endswith("/manifest.json")
    )

    packages: dict[str, ProviderPackage] = {}
    rejected: list[str] = []
    for manifest_path in manifests:
        parts = PurePosixPath(manifest_path).parts
        explicit = False
        if len(parts) == 2:
            folder_parts = (parts[0],)
            explicit = parts[0] == "provider"
        elif len(parts) == 3 and parts[0] == "providers":
            folder_parts = parts[:2]
            explicit = True
        else:
            continue
        folder = "/".join(folder_parts)
        folder_name = folder_parts[-1]
        prefix = f"{folder}/"
        folder_files = {
            path[len(prefix) :]: content
            for path, content in files.items()
            if path.startswith(prefix) and len(path) > len(prefix)
        }
        if not folder_files:
            continue
        try:
            if _MARKER_NAME in folder_files:
                raise ArchiveError(f"{folder}: the provider contains a reserved marker filename.")
            manifest = _validate_manifest(folder_files["manifest.json"], folder_name)
        except ArchiveError as err:
            if explicit:
                raise
            # A top-level folder such as frontend/manifest.json may be a web app
            # manifest or an example, not a Music Assistant provider. Ignore it
            # when other valid providers exist and report it only if none do.
            rejected.append(str(err))
            continue
        domain = manifest["domain"]
        if domain in packages:
            raise ArchiveError(f"The archive contains two providers with the domain {domain!r}.")
        packages[domain] = ProviderPackage(
            domain=domain,
            name=manifest["name"],
            description=manifest["description"],
            provider_type=manifest["type"],
            manifest_version=manifest["version"],
            requirements=tuple(manifest["requirements"]),
            package_hash=_hash_files(folder_files),
            files=folder_files,
        )

    if not packages:
        detail = ""
        if rejected:
            detail = " Rejected candidates: " + "; ".join(rejected[:3])
        raise ArchiveError(
            "No Music Assistant provider was found. Expected <domain>/manifest.json, "
            f"providers/<domain>/manifest.json or provider/manifest.json.{detail}"
        )
    return sorted(packages.values(), key=lambda package: package.domain)
