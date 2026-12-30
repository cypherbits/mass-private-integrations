# Provider author guide

This guide explains how to structure a GitHub repository so **MASS Private Integrations** detects, validates, installs and updates it as a Music Assistant provider.

It covers the packaging contract enforced by this add-on. The provider implementation itself follows Music Assistant's provider API and is outside the scope of this guide. For the Python code, start from the official [community provider template](https://github.com/music-assistant/community-provider-template) and the [provider development documentation](https://contributors.music-assistant.io/providers/).

## How the manager finds a provider

The add-on downloads a GitHub tarball, removes the repository's top-level folder, and looks for provider folders with this layout:

```text
<repository root after removing the tarball top-level folder>/
├── my_provider/
│   ├── manifest.json
│   ├── __init__.py
│   └── ...
```

```text
my_provider_repository/
└── providers/
    └── my_provider/
        ├── manifest.json
        ├── __init__.py
        └── ...
```

```text
my_provider_repository/
└── provider/
    ├── manifest.json
    ├── __init__.py
    └── ...
```

Rules:

- In `<folder>/manifest.json`, the folder name must equal the `domain` in the manifest.
- In `providers/<folder>/manifest.json`, the folder name must equal the `domain`.
- The special folder `provider/` may contain any valid domain.
- Only files inside the provider folder are packaged and installed. README files, tests, CI workflows and other files outside the folder are ignored.
- A repository may contain several providers under `providers/<domain>/`. The GUI lets the user choose which one to install.
- Two providers with the same domain in one archive are rejected.
- A `manifest.json` in an unrelated top-level folder (for example a PWA `frontend/manifest.json`) is ignored when at least one valid provider exists. Explicit `providers/<domain>/manifest.json` and `provider/manifest.json` layouts report their errors directly.

## Minimal example

```text
my-provider/
├── manifest.json
├── __init__.py
├── icon.svg
└── ...
```

`manifest.json`:

```json
{
  "type": "music",
  "domain": "my_provider",
  "name": "My Provider",
  "description": "What this provider does.",
  "version": "1.0.0",
  "requirements": ["httpx>=0.27"],
  "codeowners": ["your-github-handle"],
  "documentation": "https://github.com/you/my-provider#readme",
  "support_url": "https://github.com/you/my-provider/issues"
}
```

`__init__.py` must implement the Music Assistant provider entry point (`async def setup(...)`), the class for the declared provider type, and any setup flow or configuration entries it needs. The add-on does not validate the Python API; Music Assistant imports and loads the provider when it starts or when the provider is configured.

## Manifest reference

The add-on validates these fields:

| Field | Required | Rule |
|---|---|---|
| `domain` | Yes | `^[a-z][a-z0-9_]{0,63}$` |
| `name` | Yes | Non-empty string |
| `type` | Yes | `^[a-z][a-z0-9_]{0,31}$`; use a real Music Assistant provider type such as `music`, `player`, `metadata`, `plugin` or `audio_analysis` |
| `description` | No | String when present |
| `version` | No | String when present |
| `requirements` | No | List of plain Python package requirement strings |

Other fields used by Music Assistant (`codeowners`, `documentation`, `support_url`, `stage`, `multi_instance`, `depends_on`, and so on) are not validated by the add-on, but they are preserved in the installed `manifest.json`.

### Python requirements

Allowed:

```json
"requirements": ["httpx>=0.27", "yt-dlp[default]>=2026.8.18"]
```

Each requirement must:

- start with an alphanumeric character;
- contain only letters, digits, `.`, `_`, `-`, `[`, `]`, `,`, `<`, `>`, `=`, `!`, `~`, `;`, `+`, `*`, spaces or parentheses;
- be at most 200 characters long.

Rejected:

- URLs (`https://...`);
- direct references (`package @ ...`);
- local paths (`-e .`, `./package`, `/path`);
- options starting with `-`.

The add-on does not install requirements. Music Assistant installs them into its own Python environment when it loads the provider. They can conflict with packages shipped by Music Assistant.

## Limits and safety checks

- Compressed GitHub tarball: at most **32 MiB**.
- Extracted content: at most **64 MiB**.
- Single file: at most **16 MiB**.
- Archive entries: at most **20,000**.
- The archive must be a gzip tarball as produced by GitHub.
- Absolute paths and path traversal (`..`) are rejected.
- Symlinks and hard links are skipped.
- The provider folder must not contain `.mass_private_integrations.json`. That filename is reserved for the add-on's ownership marker.

The package hash is computed from every file in the provider folder, including `manifest.json`. A change to any packaged file produces a new hash.

## Domains, collisions and ownership

The following domains are reserved by the add-on:

```text
community_catalog, hass, homeassistant, providers
```

When installing a provider:

- A domain already managed by this add-on is refused; use **Update** instead.
- A folder or entry with the same name already present in the Music Assistant providers directory without the add-on's ownership marker returns `409 folder_exists`.
- The install error then offers an **Override the existing folder** checkbox. Only when the user ticks it and confirms does the add-on replace the unmanaged entry.
- The previous unmanaged folder is replaced without keeping a copy. If the new provider fails verification, the override is rolled back by removing the new folder.
- In **verified mode** (a validated Music Assistant administrator token), the add-on also checks Music Assistant's provider manifests and refuses a domain already installed from another source, such as the official community catalog.
- In **basic mode** (no verified API token), that official-catalog collision cannot be checked. Installing a custom provider with the same domain as an official catalog provider can shadow it.

Overriding a provider that ships built into Music Assistant is technically possible when its folder is detected, but not recommended: a Music Assistant update may recreate its own files.

## GitHub references and updates

The add-on supports four tracking modes:

| Mode | Behaviour |
|---|---|
| `release` | Uses the latest published non-prerelease GitHub release. Fails when the repository has no release. |
| `branch` | Tracks the head of the named branch, or the default branch when left empty. |
| `tag` | Pins the selected tag. |
| `commit` | Pins a commit SHA of 7 to 40 hexadecimal characters. |

Notes:

- The manifest's `version` field is informational for this add-on. Updates are detected by the GitHub commit and the content hash, not by `version`.
- Tag and commit tracking are fixed and never report updates.
- Release and branch tracking report an update when the resolved commit or provider content changes.
- A repository with several providers and prefixed release tags (for example `my_provider-v1.2.0`) should use an explicit **tag**, **branch** or **commit**. The `release` mode resolves the repository's latest release, which may belong to another provider.
- A private repository needs a GitHub token with read access to **Contents** and **Metadata** (for example a fine-grained token with Contents: Read-only and Metadata: Read-only).

## How validation and installation work

1. **Inspect repository** in the add-on downloads the selected ref, validates the archive and lists the providers found.
2. **Install** stores the validated package in the add-on data directory and prepares the target version.
3. The add-on uploads changed provider folders into the Music Assistant container using Docker. A hidden staging directory is created inside the providers directory, so the process does not depend on `/tmp` (the official Music Assistant add-on mounts `/tmp` as tmpfs).
4. Music Assistant is restarted once for the batch of changes. In verified mode, restarts are deferred while music is playing or while playback state cannot be confirmed.
5. In verified mode, the add-on checks registered provider manifests and configured provider instances. A failed update is rolled back and that version is quarantined.
6. When the Supervisor recreates the Music Assistant container, the add-on notices the new container and re-applies the desired provider set.

A first install that fails and rolls back cleanly does not leave a record in the provider list.

## Basic mode vs verified mode

The Music Assistant API token is optional.

| Capability | Basic mode | Verified mode |
|---|---|---|
| Install, update, remove and re-sync | Yes | Yes |
| Automatic re-sync after container recreation | Yes | Yes |
| Playback-aware deferred restarts | No | Yes |
| Provider manifest and instance health checks | No; only checks that the container stays running | Yes |
| Rollback when a configured provider instance fails to load | No | Yes |
| Official-catalog collision check | No | Yes |

A rejected token falls back to basic mode and never causes rollback loops. The token is validated against authenticated administrator endpoints, not against the public `info` endpoint.

## Comparison with the official Music Assistant community catalog

Passing this add-on's validation does **not** mean a provider is eligible for the official community catalog. The official catalog has additional requirements and a curated release process:

| Requirement | This add-on | Official community catalog |
|---|---|---|
| Repository visibility | Public or private | Public and not archived |
| Open source licence | Not checked | Required and recognised by GitHub |
| Folder layouts | `<domain>/`, `providers/<domain>/`, `provider/` | The same three layouts |
| Manifest validation | Basic fields and plain requirements | Stricter: strict JSON, 16 KiB limit, at most 10 codeowners and 50 requirements, no duplicate keys or NaN/Infinity |
| Requirements | Plain package strings, max 200 characters | No URLs, markers or options; max 100 characters; wheels for linux amd64 and arm64 |
| Distribution | Release, branch, tag or commit | Published GitHub release only, with a version tag (`MAJOR.MINOR.PATCH`, optional `v`, optional per-provider tag prefix) |
| Dependency handling | Music Assistant installs requirements in its own environment | Dependencies resolved and isolated by the catalog; clashes reject the release |
| Admission | Immediate | Submission form, registry checks and review |
| Channels | Uses the installed Music Assistant version | Separate nightly, beta and stable channels |
| Removal/blocking | User removes the provider | Registry maintainers can withdraw or block providers |
| Icon | Not required by this add-on | Optional `icon.svg`, max 5 KB, draw-only |

A provider that meets the official catalog requirements will normally pass this add-on's packaging validation. The reverse is not necessarily true.

## Checklist before publishing

- [ ] Provider lives in `<domain>/`, `providers/<domain>/` or `provider/`.
- [ ] Folder name matches `manifest.json`'s `domain`, except in `provider/`.
- [ ] `manifest.json` has `type`, `domain` and `name`.
- [ ] `domain` is lowercase, unique and not reserved.
- [ ] `__init__.py` implements the Music Assistant provider entry point.
- [ ] Requirements are plain packages without URLs or paths and are compatible with Music Assistant's environment.
- [ ] Provider folder contains no `.mass_private_integrations.json`.
- [ ] Archive and files stay within the size limits.
- [ ] A release, branch, tag or commit is available to track.
- [ ] For multi-provider repositories with prefixed release tags, an explicit tag, branch or commit is used.
- [ ] The repository is inspected with **Providers → Add provider → Inspect repository** before installation.

## Common validation errors

| Error | Cause |
|---|---|
| `No Music Assistant provider was found` | No supported provider folder with `manifest.json` was found. |
| `The folder 'x' does not match its provider domain 'y'` | Folder name and manifest `domain` differ. |
| `manifest.json has an invalid or missing domain` | `domain` is missing or does not match the required pattern. |
| `manifest.json has no name` | `name` is missing or empty. |
| `manifest.json has an invalid or missing type` | `type` is missing or does not match the required pattern. |
| `requirement ... is not a plain package requirement` | URL, path or option used in `requirements`. |
| `the provider contains a reserved marker filename` | `.mass_private_integrations.json` is present in the provider folder. |
| `The archive contains two providers with the domain 'x'` | Duplicate domain in the repository. |
| `A provider folder named 'x' already exists ... Enable the override option` | An unmanaged folder or entry with the same domain exists; tick the override checkbox to replace it. |
| `staged provider ... is missing` | Old add-on versions used `/tmp`, which is a tmpfs in the official Music Assistant add-on. Fixed in 0.1.5 by staging inside the providers directory. |
