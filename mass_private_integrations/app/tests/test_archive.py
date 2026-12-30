"""Archive discovery and validation."""

from __future__ import annotations

import io
import tarfile

import pytest

from mass_private_integrations.archive import extract_providers
from mass_private_integrations.errors import ArchiveError
from tests.helpers import make_tarball, provider_files, provider_tarball


def test_discovers_top_level_provider_folder() -> None:
    packages = extract_providers(provider_tarball("ytmusic_free", marker="release"))
    assert [package.domain for package in packages] == ["ytmusic_free"]
    package = packages[0]
    assert package.name == "Sample Music"
    assert package.provider_type == "music"
    assert "manifest.json" in package.files
    assert "__init__.py" in package.files
    assert len(package.package_hash) == 64


@pytest.mark.parametrize("layout", ["top", "providers", "provider"])
def test_supports_all_community_catalog_layouts(layout: str) -> None:
    packages = extract_providers(provider_tarball("demo_provider", layout=layout))
    assert len(packages) == 1
    assert packages[0].domain == "demo_provider"


def test_same_files_produce_same_hash_regardless_of_root_folder() -> None:
    first = extract_providers(provider_tarball("demo", top="repo-1111111"))
    second = extract_providers(provider_tarball("demo", top="repo-2222222"))
    assert first[0].package_hash == second[0].package_hash
    changed = extract_providers(provider_tarball("demo", marker="v2"))
    assert changed[0].package_hash != first[0].package_hash


def test_discovers_multiple_providers() -> None:
    files = provider_files("alpha")
    files.update(provider_files("beta", version="1.2.3"))
    packages = extract_providers(make_tarball(files))
    assert [package.domain for package in packages] == ["alpha", "beta"]
    assert packages[1].manifest_version == "1.2.3"


def test_reads_version_and_requirements() -> None:
    data = provider_tarball(
        "ytmusic_free",
        version="1.7.3",
        requirements=["yt-dlp[default]>=2026.8.18", "ytmusicapi>=1.7.0"],
    )
    package = extract_providers(data)[0]
    assert package.manifest_version == "1.7.3"
    assert package.requirements == ("yt-dlp[default]>=2026.8.18", "ytmusicapi>=1.7.0")


def test_rejects_missing_manifest() -> None:
    with pytest.raises(ArchiveError, match="No Music Assistant provider"):
        extract_providers(make_tarball({"README.md": "hello", "other/file.py": "x"}))


def test_rejects_domain_folder_mismatch() -> None:
    files = provider_files("real_domain")
    files["wrong_folder/manifest.json"] = files.pop("real_domain/manifest.json")
    with pytest.raises(ArchiveError, match="does not match"):
        extract_providers(make_tarball(files))


def test_rejects_invalid_manifest_json() -> None:
    with pytest.raises(ArchiveError, match="not valid JSON"):
        extract_providers(make_tarball({"demo/manifest.json": "{broken"}))


def test_rejects_url_requirement() -> None:
    with pytest.raises(ArchiveError, match="URL and path requirements"):
        extract_providers(
            provider_tarball("demo", requirements=["evil @ https://example.com/x.whl"])
        )
    with pytest.raises(ArchiveError, match="URL and path requirements"):
        extract_providers(provider_tarball("demo", requirements=["-e ."]))


def test_rejects_duplicate_domains() -> None:
    files = provider_files("demo")
    files["providers/demo/manifest.json"] = files["demo/manifest.json"]
    files["providers/demo/__init__.py"] = "x"
    with pytest.raises(ArchiveError, match="two providers"):
        extract_providers(make_tarball(files))


def test_rejects_reserved_marker_name() -> None:
    files = provider_files("demo")
    files["demo/.mass_private_integrations.json"] = "{}"
    with pytest.raises(ArchiveError, match="reserved marker"):
        extract_providers(make_tarball(files))


def test_rejects_path_traversal() -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, content in (("repo-x/../evil.txt", b"x"),):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))
    with pytest.raises(ArchiveError, match="Unsafe archive path"):
        extract_providers(buffer.getvalue())


def test_ignores_unrelated_web_app_manifest_when_a_provider_exists() -> None:
    files = provider_files("real_provider")
    files["frontend/manifest.json"] = '{"name": "Web app", "short_name": "app"}'
    packages = extract_providers(make_tarball(files))
    assert [package.domain for package in packages] == ["real_provider"]


def test_reports_rejected_candidates_when_no_provider_is_valid() -> None:
    with pytest.raises(ArchiveError, match="Rejected candidates"):
        extract_providers(make_tarball({"frontend/manifest.json": '{"name": "Web app"}'}))


def test_explicit_provider_layout_still_reports_invalid_manifest() -> None:
    files = provider_files("demo")
    remapped = {
        f"providers/demo/{path.split('/', 1)[1]}": content for path, content in files.items()
    }
    remapped["providers/demo/manifest.json"] = "{broken"
    with pytest.raises(ArchiveError, match="not valid JSON"):
        extract_providers(make_tarball(remapped))


def test_skips_symlinks() -> None:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, content in provider_files("demo").items():
            raw = content.encode()
            info = tarfile.TarInfo(f"repo-x/{path}")
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))
        link = tarfile.TarInfo("repo-x/demo/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        archive.addfile(link)
    packages = extract_providers(buffer.getvalue())
    assert "link" not in packages[0].files
