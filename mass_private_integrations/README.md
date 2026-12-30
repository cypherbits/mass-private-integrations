# MASS Private Integrations

Manage Music Assistant providers from public or private GitHub repositories that are **not in Music Assistant's official community catalog**.

- Add by repository URL or browse repositories visible to your GitHub token.
- Follow a release (recommended), branch, tag or commit.
- Validation, one restart per change, playback-aware deferred restarts, automatic rollback and quarantine of failed versions.
- Re-applies providers automatically when the Music Assistant container is recreated.
- Never overwrites provider folders it did not install unless you explicitly tick the override checkbox shown when the install reports an existing folder.

## Before you start

1. Turn **Protection mode** off for this add-on. Docker socket access is required.
2. Optionally save a GitHub token in **Settings** (Contents: Read-only, Metadata: Read-only) for private repositories.
3. Optionally save a Music Assistant URL (`http://homeassistant.local:8095`) and an administrator token. This enables **verified mode**: playback checks, provider instance health checks, rollback and official-catalog collision checks. Without it the add-on works in **basic mode**, installing and restarting providers like the Provider Watcher. A rejected token falls back to basic mode and never causes rollback loops.

## Install a provider

1. Open **MASS Integrations** in the Home Assistant sidebar.
2. Go to **Providers → Add provider**.
3. Paste a GitHub URL or browse repositories.
4. Choose release, branch, tag or commit, then **Inspect repository**.
5. Select the provider, confirm that you trust the code and install it.
6. Music Assistant restarts once. Add and configure the provider in Music Assistant as usual.

If the official community catalog lists the provider, install it from Music Assistant's Marketplace instead. This add-on is for everything outside that catalog.

## Building a provider

If you want this add-on to read your repository as a Music Assistant provider, the packaging contract is documented in [docs/PROVIDER_AUTHORING.md](https://github.com/cypherbits/mass-private-integrations/blob/main/docs/PROVIDER_AUTHORING.md): folder layouts, `manifest.json`, requirements, limits, GitHub tracking modes and the override rules.

## Safety

Custom providers run inside Music Assistant with the same permissions as the server. They are not reviewed or sandboxed. Their Python requirements are installed by Music Assistant into its own environment and can conflict with it. Health checks and rollback are best-effort and depend on verified mode; basic mode only checks that the container stays running. Read the full documentation, limitations and recovery steps in the repository README.
