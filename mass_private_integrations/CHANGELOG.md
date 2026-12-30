# Changelog

## 0.1.5

- Fixed `staged provider ... is missing` on Music Assistant installations whose `/tmp` is a tmpfs (the official add-on uses `tmpfs: true`). Staging now happens in a hidden directory inside the providers directory and is uploaded there with the same Docker archive API.
- The GUI sidebar logo and browser favicon now use the add-on's own icon.

## 0.1.4

- Fixed a mismatch between the pre-install inspection and the container helper: files, symlinks and folders without a valid ownership marker are now all detected as existing entries before a provider record is created.
- A folder conflict found late by the container helper is converted into `409 folder_exists`, removes the provisional record and opens the override checkbox instead of leaving a failed provider in the list.
- Failed first installs whose rollback completes cleanly no longer leave a ghost record; old ghost records are cleaned automatically on reconciliation.
- The install modal now stays open when applying changes fails, shows the error and scrolls it into view. Deferred API states are no longer mislabeled as "already installed".
- Switching between provider candidates clears a previous override prompt.

## 0.1.3

- Added an add-on icon: the official Music Assistant mark on a dark blue rounded background with "PRIVATE" and "INTEGRATIONS" lettering.

## 0.1.2

- Installing a provider whose folder already exists in the Music Assistant container is still refused by default.
- The install error now offers an explicit **Override the existing folder** checkbox. Only with that opt-in does the backend allow replacing the unmanaged folder.
- The override is passed to the container helper as an allow-list for the specific domain. Removal of unmanaged folders is still refused.
- If an overridden install fails verification, the new folder is removed; the previous unmanaged folder is not kept.

## 0.1.1

- Fixed the web interface showing "The frontend has not been built": the S6 base image dropped the Dockerfile environment before starting `run.sh`, so the backend never saw `MASS_STATIC_DIR` or `MASS_REQUIRE_INGRESS`.
- Restored the Ingress header guard that was disabled by the same environment issue.
- Normalized `run.sh` line endings and added `.gitattributes` so Windows checkouts build cleanly.
- The add-on now refuses to start in add-on mode if the frontend assets are missing.
- Added a container smoke test to CI: served UI, JS asset, and Ingress guard.
- Music Assistant API stays optional with two explicit modes:
  - Basic mode without a verified token: Docker-based install, update, remove and re-sync.
  - Verified mode with an administrator token validated against authenticated endpoints: playback-aware deferral, manifest and configured-instance health checks, rollback and official-catalog collision checks.
- A rejected token now falls back to basic mode instead of causing rollback loops. A previously verified token remains trusted through a temporary Music Assistant outage.
- Health verification now also inspects configured provider instances through `config/providers`, so an update that loads but errors during setup is rolled back.
- Automatic restarts are deferred when verified mode cannot determine the playback state.
- Validation errors from the API are returned as readable strings and parsed safely by the GUI.
- Added a GUI action to retry a quarantined version.
- Remove is now available while an update is offered.
- "Check all updates" now reports failed checks instead of claiming everything is up to date.
- Provider metadata (name, description, requirements, manifest version) is refreshed after updates.
- Unrelated top-level manifests such as a PWA `frontend/manifest.json` no longer break repository inspection.
- Applying pending changes during playback now asks for confirmation.
- Blank default branch no longer leaves a stale warning during inspection.
- The "First provider installed" checklist item now counts only installed providers.

## 0.1.0

- First release of the custom provider lane.
- Add providers from public or private GitHub repositories with release, branch, tag or commit tracking.
- React GUI served through Home Assistant Ingress.
- Docker Engine API reconciliation with atomic folder swaps and ownership markers.
- Playback-aware restart deferral through the optional Music Assistant API.
- Health verification, automatic rollback and failed-version quarantine.
- Automatic re-sync after the Music Assistant container is recreated.
- Activity log, masked secrets and manual sync controls.
