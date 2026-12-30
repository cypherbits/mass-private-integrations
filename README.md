# MASS Private Integrations

A Home Assistant add-on that manages **Music Assistant providers from GitHub repositories that are not in Music Assistant's official community catalog** — private repositories, internal forks, betas, or providers that have not been approved/listed yet.

The add-on has its own GUI inside Home Assistant (Ingress) and keeps its own state. It is not an official Music Assistant or Home Assistant project.

> **Prefer the official catalog when a provider is listed there.** It installs providers with isolated dependencies, signature of the curator index and native rollback. This add-on exists for everything the official catalog cannot serve: arbitrary public repositories and private repositories.

## Features

- Add providers from a GitHub URL (`owner/repo` or `https://github.com/owner/repo`) or browse every repository a token can read.
- Track a **release**, **branch**, **tag** or exact **commit**. Release is the default.
- Supports the provider layouts Music Assistant's community catalog accepts:
  - `<domain>/manifest.json`
  - `providers/<domain>/manifest.json`
  - `provider/manifest.json`
- Safe tarball handling: download and extraction limits, path-traversal protection, no symlinks, manifest validation, and URL/path requirements refused.
- One restart per batch of changes, and only when something actually changed.
- **Basic and verified modes.** No Music Assistant API token is required: basic mode installs and restarts providers at container level, like the Provider Watcher. Adding an administrator token enables the verified extras below.
- **Playback-aware restarts (verified mode):** while music is playing, or while the verified API cannot confirm playback state, automatic restarts are deferred until you confirm or playback stops. Automatic updates never interrupt playback.
- **Health verification and rollback (verified mode):** after a restart the add-on checks registered manifests and configured provider instances (`config/providers`). A failed update is rolled back and that version is quarantined.
- **Automatic re-sync:** Supervisor recreates the Music Assistant container from its image on updates/reboots, which wipes injected files. The add-on notices the new container and re-applies the desired provider set.
- Ownership markers: the add-on only replaces or deletes provider folders it installed. A folder it does not own is left untouched unless the install error offers and you tick the explicit **Override the existing folder** checkbox. The previous folder is replaced without keeping a copy; an override that fails verification is rolled back by removing the new folder.
- Activity log, masked secrets, write-only token fields and an admin-only Ingress panel.

## Requirements

- Home Assistant **2026.12** or newer (Ingress user headers and path-prefix handling).
- Music Assistant add-on **2.11** or newer. The container check was validated against `ghcr.io/music-assistant/server:2.11.1` and the official add-on layout; current stable is 2.11.3.
- `amd64` or `aarch64`.
- This add-on's **Protection mode turned off**. It uses `docker_api: true`, which grants access to the Docker socket. Home Assistant rates this add-on 1/6 for that reason.
- A long-lived GitHub token for private repositories: fine-grained token with **Contents: Read-only** and **Metadata: Read-only**.
- Optional: a Music Assistant administrator token. It enables verified mode (playback checks, instance health checks and official-catalog collision checks). Without it the add-on runs in basic mode.

## Installation

1. In Home Assistant open **Settings → Add-ons → Add-on Store** (or **Settings → Apps → App store**).
2. Open the three-dot menu → **Repositories** and add this repository URL:
   `https://github.com/cypherbits/mass-private-integrations`
3. Install **MASS Private Integrations**.
4. On the add-on page, turn **Protection mode** off and start the add-on.
5. Open **MASS Integrations** in the sidebar.
6. In **Settings**, save:
   - the GitHub token (optional for public repositories),
   - the Music Assistant URL (usually `http://homeassistant.local:8095`) and an administrator token (optional, but strongly recommended).
7. Go to **Providers → Add provider**, inspect a repository and install a provider.
8. Add the provider in Music Assistant under **Settings → Music sources** (or the matching player/plugin section) as usual.

## Music Assistant API token: basic vs. verified mode

The API is on port **8095**, not the web UI ingress port 8094. In Music Assistant open **Settings → your user → API tokens**, create a long-lived token for an administrator and paste it in the add-on settings.

Music Assistant's `info` endpoint is unauthenticated, so it cannot prove that a token works. When you press **Test connection**, or when settings are saved, the add-on validates the token against authenticated administrator endpoints. Only then does it enter **verified mode**.

| Capability | Basic mode (no verified token) | Verified mode (validated admin token) |
|---|---|---|
| Install, update, remove and re-sync via Docker | Yes | Yes |
| Survive Music Assistant container recreation | Yes | Yes |
| Playback-aware deferred restarts | No | Yes |
| Manifest and configured-instance health checks after restart | No; only checks that the container stays running | Yes |
| Rollback of a provider instance that fails to load | No | Yes |
| Detect collisions with providers installed from the official catalog | No | Yes |

If a configured token is rejected or lacks permissions, the add-on reports **Token rejected — basic mode** and continues to work in basic mode. A bad token never causes installation rollback loops. A token that was valid before stays trusted through a temporary Music Assistant outage; in that state automatic restarts are deferred instead of silently dropping to basic checks.

The verified checks use `providers/manifests`, `config/providers` and `player_queues/all`.

## How custom installation works

```text
GitHub ──tarball──▶ validate ──▶ /data/packages/<domain>/<hash>/
                                         │
                             reconcile desired vs. container
                                         │
                    Docker Engine API: upload + atomic swap + marker
                                         │
                             restart container once
                                         │
          verified mode: check manifests + instances ──▶ rollback if failed
```

Everything below `/data` belongs to the add-on:

- `settings.json`, `secrets.json` (`0600`), `state.json`, `activity.json`;
- `packages/<domain>/<hash>/`: validated provider versions;
- `staging/`: reserved for transient work.

Injected provider folders contain `.mass_private_integrations.json` with the domain and package hash. A folder without that marker is considered foreign and is never touched.

## Provider author guide

If you maintain a provider and want this add-on to detect and install it, see [docs/PROVIDER_AUTHORING.md](docs/PROVIDER_AUTHORING.md). It documents the supported repository layouts, `manifest.json` fields, requirements, size limits, ownership and override rules, GitHub tracking modes, basic vs. verified checks and how the requirements compare with the official Music Assistant community catalog.

## Important limitations

- **Custom code is not reviewed by Music Assistant or by this add-on.** It runs inside the Music Assistant server with all its permissions. The add-on validates structure and limits, not behaviour.
- **No sandbox.** Install only code and sources you trust.
- **Python requirements** declared by a provider are installed by Music Assistant into its own Python environment when the provider loads. They can clash with Music Assistant's packages. The add-on rejects URL and path requirements, but cannot resolve dependency conflicts.
- **Restarts are unavoidable.** Injected code is discovered when Music Assistant starts. Installing, updating or removing a custom provider restarts Music Assistant.
- **Container recreation wipes injected files.** The add-on repairs this automatically, but if the add-on is stopped while the Music Assistant container is recreated, providers stay missing until both are running again.
- **Basic mode has fewer guarantees.** Without a verified Music Assistant API token, restarts are not checked against playback, a provider that fails to load is not detected automatically, and a provider already installed from the official catalog with the same domain is not detected. In that case the injected folder can shadow the other provider.
- **Verified rollback is best-effort.** It relies on the Music Assistant API being reachable to confirm that the server and its configured provider instances recovered. A provider that prevents Music Assistant from starting is rolled back when rollback can still reach the container; if Docker itself cannot recover the container, use the Music Assistant add-on's restart/rebuild controls or the recovery steps below. A brand-new provider with no settings entry yet can only be checked by manifest registration, because Music Assistant imports it when you add it.
- A provider that is later admitted to the official catalog should be removed here and installed from the official catalog. In verified mode the add-on refuses to install a domain that Music Assistant already reports as installed by another source.
- Removing a provider does not delete Music Assistant's own settings entries. Reinstalling the same provider restores them.
- Secrets are stored unencrypted in `/data/secrets.json` (owner-only) and are included in Home Assistant backups of this add-on.

## Migrating from the `ytmusic-free-provider` watcher

Both tools would inject the same folder and fight over restarts. To migrate:

1. In Home Assistant stop and uninstall the **Provider Watcher** add-on (or remove a locally installed watcher).
2. In MASS Private Integrations add `sproft/ytmusic-free-provider`, follow **Release**, inspect and install `ytmusic_free`.
3. Restart Music Assistant if the restart was deferred.
4. Existing Music Assistant settings for YouTube Music (Free) are kept because they live in Music Assistant's own storage.

## Recovery

If a custom provider leaves Music Assistant unstable and the add-on itself cannot be reached:

1. Stop MASS Private Integrations so it cannot re-inject anything.
2. From a shell with Docker access, remove the offending folder inside the Music Assistant container, for example:
   ```sh
   docker exec <music-assistant-container> rm -rf \
     /app/venv/lib/pythonX.Y/site-packages/music_assistant/providers/<domain>
   ```
   Find the exact path with `docker exec <container> /app/venv/bin/python -c "import sysconfig; print(sysconfig.get_path('purelib'))"`.
3. Restart the Music Assistant container from Home Assistant.
4. Remove the provider in the add-on GUI before starting the add-on again, or restore an add-on backup from before the installation.

## Development

```sh
# Backend
cd mass_private_integrations/app
uv sync --group dev
uv run ruff check .
uv run pytest -q

# Frontend
cd mass_private_integrations/frontend
npm ci
npm run build

# Build the add-on image locally (amd64 default)
cd mass_private_integrations
docker build -t mass-private-integrations:local .
```

Run the backend locally against a built frontend:

```sh
cd mass_private_integrations/app
MASS_DATA_DIR=/tmp/mpi-data MASS_STATIC_DIR=../frontend/dist \
MASS_DOCKER_SOCKET=/var/run/docker.sock MASS_REQUIRE_INGRESS=false \
PORT=8099 uv run python -m mass_private_integrations
```

The test suite covers archive validation, GitHub client behaviour, the JSON-RPC client, both API modes (basic mode, verified mode, rejected-token fallback, unknown playback state), provider lifecycle (install, update, deferred playback, recreated container, failed update and failed-instance rollback, quarantine, removal rollback, collisions), ingress authentication, validation errors, secret redaction and the container helper scripts. CI also builds the add-on image and smoke-tests its S6 entrypoint, served frontend, JS asset and Ingress guard.

## Project layout

```text
repository.yaml
mass_private_integrations/
  config.yaml, build.yaml, Dockerfile, run.sh
  app/
    mass_private_integrations/   Python backend
    tests/
  frontend/                      React + TypeScript GUI
.github/workflows/ci.yml
```

## License

MIT
