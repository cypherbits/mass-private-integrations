import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  CloudDownload,
  ExternalLink,
  GitBranch,
  GitCommitHorizontal,
  GitPullRequest,
  History,
  Music2,
  Package,
  Plug,
  RefreshCw,
  Search,
  Sparkles,
  Tag,
  Trash2,
  Users,
} from "lucide-react";
import { api, ApiError } from "../api";
import type {
  GitHubRepo,
  InspectResponse,
  ProviderView,
  RefType,
  Settings,
  Status,
  SyncResult,
} from "../types";
import {
  Alert,
  Badge,
  formatDate,
  Modal,
  providerTypeLabel,
  ShortHash,
  Spinner,
  StatusBadge,
  type ToastKind,
} from "../ui";

interface Props {
  providers: ProviderView[];
  status: Status;
  settings: Settings;
  notify: (kind: ToastKind, text: string) => void;
  refresh: () => Promise<void>;
}

function syncToast(sync: SyncResult): { kind: ToastKind; text: string } {
  if (sync.action === "applied") return { kind: "success", text: sync.message };
  if (sync.action === "error") return { kind: "error", text: sync.message };
  if (sync.action === "deferred_playback" || sync.action === "deferred_stopped") {
    return { kind: "info", text: sync.message };
  }
  return { kind: "success", text: sync.message };
}

function typeIcon(type: string) {
  if (type === "player") return <Users size={20} />;
  if (type === "metadata") return <Sparkles size={20} />;
  if (type === "plugin") return <Plug size={20} />;
  return <Music2 size={20} />;
}

function apiModeWarning(mode: Status["music_assistant"]["mode"]): string {
  if (mode === "auth_error") {
    return "The configured Music Assistant token was rejected or lacks administrator permissions.";
  }
  if (mode === "unverified") {
    return "A Music Assistant API URL and token are configured, but they have not been verified.";
  }
  return "No verified Music Assistant administrator token is configured.";
}

export function ProvidersPage({ providers, status, settings, notify, refresh }: Props) {
  const [addOpen, setAddOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<ProviderView | null>(null);
  const [confirmApply, setConfirmApply] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [checkingAll, setCheckingAll] = useState(false);

  const pendingCount = status.pending.providers.length + status.pending.removals.length;

  async function checkAll() {
    setCheckingAll(true);
    try {
      const { results } = await api.checkAllUpdates();
      const failed = results.filter((item) => item.error);
      const available = results.filter((item) => item.update_available).length;
      if (failed.length > 0) {
        const details = failed
          .slice(0, 3)
          .map((item) => `${item.domain}: ${item.message}`)
          .join(" · ");
        notify(
          "error",
          `${failed.length} update check${failed.length === 1 ? "" : "s"} failed. ${details}`,
        );
      } else {
        notify(
          "success",
          available > 0
            ? `${available} update${available === 1 ? "" : "s"} available.`
            : "All providers are up to date.",
        );
      }
      await refresh();
    } catch (error) {
      notify("error", error instanceof Error ? error.message : "Update check failed.");
    } finally {
      setCheckingAll(false);
    }
  }

  async function run(key: string, action: () => Promise<void>) {
    setBusy(key);
    try {
      await action();
      await refresh();
    } catch (error) {
      notify("error", error instanceof Error ? error.message : "The operation failed.");
    } finally {
      setBusy(null);
    }
  }

  function checkOne(provider: ProviderView) {
    void run(`check:${provider.domain}`, async () => {
      const result = await api.checkUpdate(provider.domain);
      notify(result.update_available ? "success" : "info", result.message);
    });
  }

  function updateOne(provider: ProviderView, force = false) {
    void run(`update:${provider.domain}`, async () => {
      const result = await api.updateProvider(provider.domain, force);
      const toast = syncToast(result.sync);
      notify(toast.kind, `${provider.name}: ${toast.text}`);
    });
  }

  function applyNow() {
    setConfirmApply(false);
    void run("sync", async () => {
      const result = await api.sync(true);
      const toast = syncToast(result);
      notify(toast.kind, toast.text);
    });
  }

  function requestApply() {
    if (status.music_assistant.playing) {
      setConfirmApply(true);
    } else {
      applyNow();
    }
  }

  function removeOne(provider: ProviderView) {
    setRemoveTarget(null);
    void run(`remove:${provider.domain}`, async () => {
      const result = await api.removeProvider(provider.domain);
      const toast = syncToast(result.sync);
      notify(toast.kind, `${provider.name}: ${toast.text}`);
    });
  }

  return (
    <>
      <div className="row" style={{ marginBottom: 18 }}>
        <button
          type="button"
          className="btn"
          onClick={checkAll}
          disabled={checkingAll || providers.length === 0}
        >
          {checkingAll ? <Spinner size={14} /> : <RefreshCw size={14} />} Check all updates
        </button>
        <div className="spacer" />
        {pendingCount > 0 && (
          <button type="button" className="btn" onClick={requestApply} disabled={busy === "sync"}>
            {busy === "sync" ? <Spinner size={14} /> : <RefreshCw size={14} />} Apply {pendingCount} pending
          </button>
        )}
        <button type="button" className="btn primary" onClick={() => setAddOpen(true)}>
          <CloudDownload size={15} /> Add provider
        </button>
      </div>

      {pendingCount > 0 && (
        <div style={{ marginBottom: 16 }}>
          <Alert
            tone="warning"
            actions={
              <button type="button" className="btn small primary" onClick={requestApply} disabled={busy === "sync"}>
                Apply now and restart
              </button>
            }
          >
            <strong>Pending restart:</strong>{" "}
            {[...status.pending.providers, ...status.pending.removals].join(", ")}.
            {status.music_assistant.playing
              ? " Music is playing, so the automatic restart is deferred."
              : status.music_assistant.verified && !status.music_assistant.reachable
                ? " Verified mode cannot reach the Music Assistant API, so the automatic restart is deferred."
                : " Restart Music Assistant to finish."}
          </Alert>
        </div>
      )}

      {providers.length === 0 ? (
        <div className="card empty">
          <span className="empty-icon">
            <Package size={26} />
          </span>
          <h3>No custom providers yet</h3>
          <p>
            Install a provider that is not in Music Assistant&apos;s official community catalog.
            Paste its GitHub repository URL or choose a repository your token can read.
          </p>
          <button type="button" className="btn primary" onClick={() => setAddOpen(true)}>
            <CloudDownload size={15} /> Add your first provider
          </button>
        </div>
      ) : (
        <div className="provider-list">
          {providers.map((provider) => {
            const checkBusy = busy === `check:${provider.domain}`;
            const updateBusy = busy === `update:${provider.domain}`;
            const removeBusy = busy === `remove:${provider.domain}`;
            const isBusy = checkBusy || updateBusy || removeBusy;
            const canUpdate = provider.update !== null && provider.status !== "removing";
            const isFailedInstall =
              provider.applied_hash === null && provider.target_hash === null && provider.status === "failed";
            return (
              <article key={provider.domain} className="card provider-card">
                <div className="provider-head">
                  <span className={`provider-icon ${provider.provider_type}`}>
                    {typeIcon(provider.provider_type)}
                  </span>
                  <div className="provider-title">
                    <h3>
                      {provider.name}
                      <Badge>{providerTypeLabel(provider.provider_type)}</Badge>
                      <StatusBadge provider={provider} />
                      {provider.update && provider.status !== "removing" && (
                        <Badge tone="blue">Update {provider.update.source.version_label}</Badge>
                      )}
                    </h3>
                    <p>
                      <code>{provider.domain}</code>
                      {provider.manifest_version ? ` · manifest v${provider.manifest_version}` : ""}
                      {provider.description ? ` — ${provider.description}` : ""}
                    </p>
                  </div>
                </div>

                <div className="provider-meta">
                  <span>
                    <GitBranch size={13} /> <strong>{provider.source.repository}</strong>
                  </span>
                  <span>
                    <Tag size={13} /> {provider.source.ref_type}: <strong>{provider.source.version_label}</strong>
                  </span>
                  <span>
                    <GitCommitHorizontal size={13} /> <ShortHash value={provider.source.commit_sha} />
                  </span>
                  <span>
                    <History size={13} /> Updated {formatDate(provider.updated_at)}
                  </span>
                  {provider.applied_hash && (
                    <span title={provider.applied_hash}>
                      Package <ShortHash value={provider.applied_hash} />
                    </span>
                  )}
                </div>

                {provider.requirements.length > 0 && (
                  <div className="chips">
                    {provider.requirements.map((requirement) => (
                      <span key={requirement} className="chip">
                        {requirement}
                      </span>
                    ))}
                  </div>
                )}

                {provider.last_error && (
                  <Alert tone={provider.status === "failed" || provider.status === "quarantined" ? "error" : "warning"}>
                    {provider.status === "failed" && !provider.applied_hash
                      ? "Installation failed and was rolled back: "
                      : provider.failed_hash && provider.failed_hash !== provider.applied_hash
                        ? "The update failed and the previous version was restored: "
                        : ""}
                    {provider.last_error}
                  </Alert>
                )}

                {provider.update && provider.status !== "removing" && (
                  <Alert tone="info">
                    <strong>{provider.update.source.version_label}</strong> is available for{" "}
                    {provider.update.source.ref_type}{" "}
                    {provider.update.source.ref || ""} ({provider.update.source.commit_sha.slice(0, 7)}).
                    Installing it restarts Music Assistant.
                  </Alert>
                )}

                {provider.status === "pending" && (
                  <Alert tone="warning">
                    {provider.target_hash
                      ? `Version ${provider.source.version_label} is staged but not applied yet. It will be installed on the next restart.`
                      : "Waiting for the container to apply this change."}
                  </Alert>
                )}

                <div className="provider-actions">
                  <a
                    className="btn small ghost"
                    href={`https://github.com/${provider.source.repository}/commit/${provider.source.commit_sha}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    <ExternalLink size={13} /> Source commit
                  </a>
                  <div className="spacer" />
                  {!isFailedInstall && !provider.removing && (
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => checkOne(provider)}
                      disabled={isBusy}
                    >
                      {checkBusy ? <Spinner size={13} /> : <RefreshCw size={13} />} Check
                    </button>
                  )}
                  {provider.failed_hash && provider.applied_hash && !provider.removing && (
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => updateOne(provider, true)}
                      disabled={isBusy}
                      title="Retry the version that failed before, even though it is quarantined"
                    >
                      {updateBusy ? <Spinner size={13} /> : <RefreshCw size={13} />} Retry failed
                      version
                    </button>
                  )}
                  {canUpdate && (
                    <button
                      type="button"
                      className="btn small primary"
                      onClick={() => updateOne(provider)}
                      disabled={isBusy || provider.removing}
                    >
                      {updateBusy ? <Spinner size={13} /> : <CloudDownload size={13} />} Update to{" "}
                      {provider.update?.source.version_label}
                    </button>
                  )}
                  {!isFailedInstall && !provider.removing && (
                    <button
                      type="button"
                      className="btn small danger"
                      onClick={() => setRemoveTarget(provider)}
                      disabled={isBusy}
                    >
                      {removeBusy ? <Spinner size={13} /> : <Trash2 size={13} />} Remove
                    </button>
                  )}
                  {(isFailedInstall || provider.removing) && (
                    <button
                      type="button"
                      className="btn small danger"
                      onClick={() => setRemoveTarget(provider)}
                      disabled={isBusy}
                    >
                      {removeBusy ? <Spinner size={13} /> : <Trash2 size={13} />}{" "}
                      {provider.removing ? "Finish removal" : "Remove failed install"}
                    </button>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}

      {addOpen && (
        <AddProviderModal
          hasGitHubToken={settings.github_token_set}
          apiMode={status.music_assistant.mode}
          onClose={() => setAddOpen(false)}
          notify={notify}
          refresh={refresh}
        />
      )}

      {confirmApply && (
        <Modal
          narrow
          title="Restart Music Assistant now?"
          subtitle="Music is currently playing"
          onClose={() => setConfirmApply(false)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setConfirmApply(false)}>
                Wait until playback stops
              </button>
              <button type="button" className="btn danger" onClick={applyNow}>
                <RefreshCw size={14} /> Restart and apply
              </button>
            </>
          }
        >
          <p style={{ marginTop: 0 }}>
            Applying the pending changes restarts Music Assistant once and interrupts what is
            playing. Automatic updates would wait; applying now is your explicit choice.
          </p>
        </Modal>
      )}

      {removeTarget && (
        <Modal
          narrow
          title={`Remove ${removeTarget.name}?`}
          subtitle={removeTarget.domain}
          onClose={() => setRemoveTarget(null)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setRemoveTarget(null)}>
                Cancel
              </button>
              <button type="button" className="btn danger" onClick={() => removeOne(removeTarget)}>
                <Trash2 size={14} /> Remove provider
              </button>
            </>
          }
        >
          <p style={{ marginTop: 0 }}>
            The provider folder is removed from the Music Assistant container after a restart.
            Settings entries already stored by Music Assistant are kept, so reinstalling the same
            provider later restores them.
          </p>
          {status.music_assistant.playing && (
            <Alert tone="warning">
              Music is playing. The removal will stay pending until playback stops, unless you force
              the restart from the banner.
            </Alert>
          )}
        </Modal>
      )}
    </>
  );
}

/* ------------------------------------------------------------- add provider */

const REF_OPTIONS: { value: RefType; label: string; icon: ReactNode }[] = [
  { value: "release", label: "Release", icon: <Tag size={13} /> },
  { value: "branch", label: "Branch", icon: <GitBranch size={13} /> },
  { value: "tag", label: "Tag", icon: <GitPullRequest size={13} /> },
  { value: "commit", label: "Commit", icon: <GitCommitHorizontal size={13} /> },
];

function AddProviderModal({
  hasGitHubToken,
  apiMode,
  onClose,
  notify,
  refresh,
}: {
  hasGitHubToken: boolean;
  apiMode: Status["music_assistant"]["mode"];
  onClose: () => void;
  notify: (kind: ToastKind, text: string) => void;
  refresh: () => Promise<void>;
}) {
  const [repository, setRepository] = useState("");
  const [refType, setRefType] = useState<RefType>("release");
  const [ref, setRef] = useState("");
  const [inspecting, setInspecting] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [result, setResult] = useState<InspectResponse | null>(null);
  const [selected, setSelected] = useState("");
  const [trusted, setTrusted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsOverride, setNeedsOverride] = useState(false);
  const [overrideChecked, setOverrideChecked] = useState(false);
  const errorRef = useRef<HTMLDivElement>(null);

  const [showRepos, setShowRepos] = useState(false);
  const [repos, setRepos] = useState<GitHubRepo[] | null>(null);
  const [reposBusy, setReposBusy] = useState(false);
  const [repoQuery, setRepoQuery] = useState("");

  const filteredRepos = useMemo(() => {
    if (!repos) return [];
    const query = repoQuery.trim().toLowerCase();
    if (!query) return repos;
    return repos.filter(
      (repo) =>
        repo.full_name.toLowerCase().includes(query) ||
        (repo.description ?? "").toLowerCase().includes(query),
    );
  }, [repos, repoQuery]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape" && !inspecting && !installing) onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inspecting, installing, onClose]);

  useEffect(() => {
    if (error) {
      errorRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [error, needsOverride]);

  async function loadRepos() {
    setShowRepos(true);
    if (repos) return;
    setReposBusy(true);
    try {
      setRepos(await api.repositories());
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Could not load repositories.");
      setShowRepos(false);
    } finally {
      setReposBusy(false);
    }
  }

  async function inspect() {
    setError(null);
    if (!repository.trim()) {
      setError("Enter a GitHub repository URL or owner/repo.");
      return;
    }
    if (refType !== "release" && refType !== "branch" && !ref.trim()) {
      setError(`Enter the ${refType} to follow.`);
      return;
    }
    setInspecting(true);
    try {
      const response = await api.inspect(repository, refType, ref);
      setError(null);
      setNeedsOverride(false);
      setOverrideChecked(false);
      setResult(response);
      setSelected(response.providers[0]?.domain ?? "");
      setTrusted(false);
    } catch (err) {
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Inspection failed.");
    } finally {
      setInspecting(false);
    }
  }

  async function install() {
    if (!result || !selected || !trusted) return;
    setInstalling(true);
    setError(null);
    try {
      const response = await api.install({
        repository: result.source.repository,
        ref_type: result.source.ref_type,
        ref: result.source.ref,
        domain: selected,
        override: needsOverride && overrideChecked,
      });
      const sync = response.sync;
      const name = response.provider?.name ?? selected;
      if (sync.action === "error") {
        // Keep the modal open so the error stays visible. A first install that
        // failed rollback cleanly no longer leaves a record in the list.
        setError(`${name}: ${sync.message}`);
        notify("error", `${name}: ${sync.message}`);
        await refresh();
        return;
      }
      if (sync.action === "applied") {
        notify("success", `${name} installed. Restart Music Assistant and add it as a source or provider.`);
      } else if (
        sync.action === "deferred_playback" ||
        sync.action === "deferred_api" ||
        sync.action === "deferred_stopped"
      ) {
        notify("info", `${name} was saved. ${sync.message}`);
      } else {
        notify("success", `${name} is already installed.`);
      }
      await refresh();
      onClose();
    } catch (err) {
      if (err instanceof ApiError && err.code === "folder_exists") {
        setNeedsOverride(true);
        setOverrideChecked(false);
      }
      setError(err instanceof ApiError || err instanceof Error ? err.message : "Installation failed.");
    } finally {
      setInstalling(false);
    }
  }

  const chosen = result?.providers.find((item) => item.domain === selected);

  return (
    <Modal
      title="Add a provider from GitHub"
      subtitle="For providers not listed in Music Assistant's official community catalog."
      onClose={() => {
        if (!inspecting && !installing) onClose();
      }}
      footer={
        result ? (
          <>
            <button
              type="button"
              className="btn"
              onClick={() => {
                setResult(null);
                setError(null);
                setNeedsOverride(false);
                setOverrideChecked(false);
              }}
              disabled={installing}
            >
              <ArrowLeft size={14} /> Back
            </button>
            <div className="spacer" />
            <button
              type="button"
              className="btn primary"
              onClick={install}
              disabled={!chosen || !trusted || installing || (needsOverride && !overrideChecked)}
            >
              {installing ? <Spinner size={14} /> : <CloudDownload size={14} />}{" "}
              {needsOverride ? "Override and install" : "Install"} {chosen?.name ?? "provider"}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn" onClick={onClose} disabled={inspecting}>
              Cancel
            </button>
            <button type="button" className="btn primary" onClick={inspect} disabled={inspecting}>
              {inspecting ? <Spinner size={14} /> : <Search size={14} />} Inspect repository
            </button>
          </>
        )
      }
    >
      {error && (
        <div ref={errorRef} style={{ marginBottom: 14 }}>
          <Alert tone="error">
            {error}
            {needsOverride && (
              <label className="check-label" style={{ marginTop: 10 }}>
                <input
                  type="checkbox"
                  checked={overrideChecked}
                  onChange={(event) => setOverrideChecked(event.target.checked)}
                />
                <span>
                  <strong>Override the existing folder.</strong> The folder inside the Music
                  Assistant container will be replaced and the previous folder will not be kept. If
                  the new provider fails verification, the override is rolled back by removing the
                  new folder.
                </span>
              </label>
            )}
          </Alert>
        </div>
      )}

      {!result ? (
        <>
          <div className="field">
            <label htmlFor="repo-url">GitHub repository</label>
            <div className="row" style={{ flexWrap: "nowrap" }}>
              <input
                id="repo-url"
                className="input mono"
                placeholder="https://github.com/owner/repo or owner/repo"
                value={repository}
                onChange={(event) => setRepository(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") void inspect();
                }}
                autoFocus
              />
              <button
                type="button"
                className="btn"
                onClick={loadRepos}
                disabled={!hasGitHubToken || reposBusy}
                title={
                  hasGitHubToken
                    ? "Browse repositories visible to your token"
                    : "Add a GitHub token in Settings first"
                }
              >
                {reposBusy ? <Spinner size={14} /> : <Search size={14} />} Browse
              </button>
            </div>
            <span className="hint">
              {hasGitHubToken
                ? "Public repositories work without a token. Private ones use the token saved in Settings."
                : "No GitHub token saved. Public repositories can still be inspected; add a token in Settings for private ones."}
            </span>
          </div>

          {showRepos && (
            <div style={{ marginTop: 12 }}>
              <input
                className="input"
                placeholder="Filter your repositories…"
                value={repoQuery}
                onChange={(event) => setRepoQuery(event.target.value)}
              />
              <div className="repo-list">
                {filteredRepos.length === 0 ? (
                  <div style={{ padding: 14 }} className="muted small-text">
                    No repositories match.
                  </div>
                ) : (
                  filteredRepos.map((repo) => (
                    <button
                      key={repo.full_name}
                      type="button"
                      className="repo-item"
                      onClick={() => {
                        setRepository(repo.full_name);
                        setShowRepos(false);
                      }}
                    >
                      <div style={{ flex: 1, minWidth: 0 }}>
                        <strong>
                          {repo.full_name}{" "}
                          {repo.private && <Badge tone="violet">Private</Badge>}{" "}
                          {repo.archived && <Badge tone="amber">Archived</Badge>}
                        </strong>
                        <small>{repo.description || "No description"}</small>
                      </div>
                    </button>
                  ))
                )}
              </div>
            </div>
          )}

          <div className="field" style={{ marginTop: 16 }}>
            <span className="field-label">Follow</span>
            <div className="segmented" role="group" aria-label="Git ref type">
              {REF_OPTIONS.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  className={refType === option.value ? "active" : ""}
                  onClick={() => {
                    setRefType(option.value);
                    setRef("");
                  }}
                >
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
                    {option.icon} {option.label}
                  </span>
                </button>
              ))}
            </div>
            <span className="hint">
              {refType === "release" && "Uses the latest published GitHub release. Recommended for stable installs."}
              {refType === "branch" && "Tracks the head of a branch. New commits show up as updates."}
              {refType === "tag" && "Pins to a specific tag. The add-on will not offer updates."}
              {refType === "commit" && "Pins to an exact commit. The add-on will not offer updates."}
            </span>
          </div>

          {refType !== "release" && (
            <div className="field">
              <label htmlFor="repo-ref">
                {refType === "branch" ? "Branch" : refType === "tag" ? "Tag" : "Commit SHA"}
              </label>
              <input
                id="repo-ref"
                className="input mono"
                placeholder={
                  refType === "branch"
                    ? "Leave blank for the default branch (for example main)"
                    : refType === "tag"
                      ? "For example v1.2.0"
                      : "7 to 40 hexadecimal characters"
                }
                value={ref}
                onChange={(event) => setRef(event.target.value)}
              />
            </div>
          )}

          {apiMode !== "verified" && (
            <div style={{ marginBottom: 14 }}>
              <Alert tone="warning">
                <strong>Basic mode.</strong> {apiModeWarning(apiMode)} Installation still works, but
                playback checks, provider load verification and official-catalog collision checks
                are not available.
              </Alert>
            </div>
          )}

          <Alert tone="warning">
            <strong>Custom providers run outside the official catalog.</strong> Their approval,
            updates and support depend on their repository. The add-on validates the package
            structure, not the behaviour of the code.
          </Alert>
        </>
      ) : (
        <>
          <div className="provider-meta" style={{ marginBottom: 14 }}>
            <span>
              <GitBranch size={13} /> <strong>{result.source.repository}</strong>
            </span>
            <span>
              <Tag size={13} /> {result.source.ref_type}: <strong>{result.source.version_label}</strong>
            </span>
            <span>
              <GitCommitHorizontal size={13} /> <code>{result.source.commit_sha.slice(0, 12)}</code>
            </span>
          </div>

          <div className="field-label" style={{ marginBottom: 8 }}>
            {result.providers.length === 1
              ? "Provider found"
              : `${result.providers.length} providers found — choose one`}
          </div>
          {result.providers.map((candidate) => (
            <label
              key={candidate.domain}
              className={`candidate ${selected === candidate.domain ? "selected" : ""}`}
            >
              <input
                type="radio"
                name="provider-candidate"
                value={candidate.domain}
                checked={selected === candidate.domain}
                onChange={() => {
                  setSelected(candidate.domain);
                  setNeedsOverride(false);
                  setOverrideChecked(false);
                  setError(null);
                }}
              />
              <div style={{ flex: 1, minWidth: 0 }}>
                <strong>
                  {candidate.name} <span className="muted">· {candidate.domain}</span>
                </strong>
                <p>{candidate.description || "No description provided."}</p>
                <div className="row" style={{ marginTop: 8, gap: 6 }}>
                  <Badge>{providerTypeLabel(candidate.provider_type)}</Badge>
                  {candidate.manifest_version && (
                    <Badge tone="blue">manifest v{candidate.manifest_version}</Badge>
                  )}
                  <Badge>
                    package {candidate.package_hash.slice(0, 8)}
                  </Badge>
                </div>
                {candidate.requirements.length > 0 && (
                  <div className="chips">
                    {candidate.requirements.map((requirement) => (
                      <span key={requirement} className="chip">
                        {requirement}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </label>
          ))}

          {apiMode !== "verified" && (
            <div style={{ marginTop: 14 }}>
              <Alert tone="warning">
                <strong>Basic mode.</strong> {apiModeWarning(apiMode)} Installation still works, but
                playback checks, provider load verification and official-catalog collision checks
                are not available.
              </Alert>
            </div>
          )}

          {chosen && chosen.requirements.length > 0 && (
            <div style={{ marginTop: 14 }}>
              <Alert tone="warning">
                <strong>Python requirements:</strong> Music Assistant installs these into its own
                environment when the provider starts. They can conflict with packages shipped by
                Music Assistant.
              </Alert>
            </div>
          )}

          <div style={{ marginTop: 14 }}>
            <Alert tone="warning">
              <strong>Only install code you trust.</strong> The provider runs inside Music Assistant
              with the same access as the server and its music accounts. It is not sandboxed.
            </Alert>
          </div>

          <label className="check-label">
            <input
              type="checkbox"
              checked={trusted}
              onChange={(event) => setTrusted(event.target.checked)}
            />
            <span>
              I trust <strong>{result.source.repository}</strong> at commit{" "}
              <code>{result.source.commit_sha.slice(0, 10)}</code> and understand that installing or
              updating restarts Music Assistant.
            </span>
          </label>

          <p
            className="muted small-text"
            style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 0 }}
          >
            <CheckCircle2 size={15} />
            If music is playing, the change is saved and the restart is deferred until you confirm
            it.
          </p>
        </>
      )}
    </Modal>
  );
}
