import { useState } from "react";
import {
  Activity,
  ArrowRight,
  Box,
  CircleAlert,
  CloudDownload,
  KeyRound,
  PackageCheck,
  PlayCircle,
  RefreshCw,
  Server,
  ShieldAlert,
  Terminal,
} from "lucide-react";
import type { ActivityEntry, ProviderView, Settings, Status } from "../types";
import { Alert, Badge, formatDate, Modal, StatusBadge } from "../ui";

type Page = "overview" | "providers" | "activity" | "settings";

interface Props {
  status: Status;
  providers: ProviderView[];
  activity: ActivityEntry[];
  settings: Settings;
  syncBusy: boolean;
  onSync: (force: boolean) => void;
  onNavigate: (page: Page) => void;
}

export function DashboardPage({
  status,
  providers,
  activity,
  settings,
  syncBusy,
  onSync,
  onNavigate,
}: Props) {
  const [confirmSync, setConfirmSync] = useState(false);
  const dockerOk = status.docker.available;
  const containerOk = dockerOk && Boolean(status.container.id) && status.container.running;
  const githubOk = settings.github_token_set;
  const firstProvider = status.providers.installed > 0;
  const pendingCount = status.pending.providers.length + status.pending.removals.length;
  const ma = status.music_assistant;

  function requestSync() {
    if (ma.playing) {
      setConfirmSync(true);
    } else {
      onSync(true);
    }
  }
  const attention = providers.filter((provider) =>
    ["failed", "quarantined", "attention"].includes(provider.status),
  );

  return (
    <>
      <div className="grid-4">
        <div className="card stat">
          <div className="stat-top">
            <span className="stat-label">Docker access</span>
            <span className={`stat-icon ${dockerOk ? "green" : "amber"}`}>
              <Terminal size={18} />
            </span>
          </div>
          <div className={`stat-value small ${dockerOk ? "" : "muted"}`}>
            {dockerOk ? "Connected" : "Not available"}
          </div>
          <div className="stat-detail">
            {dockerOk ? "The add-on can reach the Docker socket." : status.docker.error ?? "Checking…"}
          </div>
        </div>

        <div className="card stat">
          <div className="stat-top">
            <span className="stat-label">Music Assistant</span>
            <span className={`stat-icon ${containerOk ? "green" : "amber"}`}>
              <Server size={18} />
            </span>
          </div>
          <div className={`stat-value small ${containerOk ? "" : "muted"}`}>
            {containerOk ? status.container.name : status.container.id ? "Container stopped" : "Not found"}
          </div>
          <div className="stat-detail">
            {containerOk ? (
              ma.verified ? (
                ma.reachable
                  ? `Verified API${ma.server_version ? ` · v${ma.server_version}` : ""} · playback checks on`
                  : "Verified mode · API temporarily unreachable"
              ) : ma.auth_error ? (
                "Token rejected — basic mode"
              ) : ma.configured ? (
                "API not verified — basic mode"
              ) : (
                "Basic mode — API not configured"
              )
            ) : (
              (status.docker.error ?? "Start the Music Assistant add-on.")
            )}
          </div>
        </div>

        <div className="card stat">
          <div className="stat-top">
            <span className="stat-label">Managed providers</span>
            <span className="stat-icon violet">
              <PackageCheck size={18} />
            </span>
          </div>
          <div className="stat-value">{status.providers.installed}</div>
          <div className="stat-detail">
            {status.providers.managed} total
            {status.providers.updates > 0 ? ` · ${status.providers.updates} update${status.providers.updates === 1 ? "" : "s"} available` : ""}
          </div>
        </div>

        <div className={`card stat ${pendingCount > 0 ? "" : ""}`}>
          <div className="stat-top">
            <span className="stat-label">Pending changes</span>
            <span className={`stat-icon ${pendingCount > 0 ? "amber" : "green"}`}>
              <RefreshCw size={18} />
            </span>
          </div>
          <div className="stat-value">{pendingCount}</div>
          <div className="stat-detail">
            {pendingCount > 0
              ? status.music_assistant.playing
                ? "Music is playing — restart deferred."
                : "A restart applies them."
              : "Container matches the add-on state."}
          </div>
        </div>
      </div>

      {!dockerOk && (
        <div style={{ marginTop: 18 }}>
          <Alert tone="warning">
            <strong>Docker access is required.</strong> Open this add-on&apos;s page in Home Assistant,
            turn <strong>Protection mode</strong> off and start it again. Without Docker the manager
            cannot inspect or update the Music Assistant container.
          </Alert>
        </div>
      )}

      {pendingCount > 0 && (
        <div style={{ marginTop: 18 }}>
          <Alert
            tone="warning"
            actions={
              <>
                <button
                  type="button"
                  className="btn small primary"
                  onClick={requestSync}
                  disabled={syncBusy}
                >
                  {syncBusy ? "Applying…" : "Apply now and restart Music Assistant"}
                </button>
                <button type="button" className="btn small" onClick={() => onNavigate("providers")}>
                  Review changes
                </button>
              </>
            }
          >
            <strong>Pending:</strong>{" "}
            {[
              ...status.pending.providers.map((domain) => `${domain} (install/update)`),
              ...status.pending.removals.map((domain) => `${domain} (remove)`),
            ].join(", ")}
            .{" "}
            {ma.playing
              ? "Music is playing in Music Assistant, so the automatic restart is deferred."
              : ma.verified && !ma.reachable
                ? "Verified mode cannot reach the Music Assistant API, so the automatic restart is deferred."
                : "Applying restarts Music Assistant once."}
          </Alert>
        </div>
      )}

      {attention.length > 0 && (
        <div style={{ marginTop: 18 }}>
          <Alert tone="error">
            <strong>Needs attention:</strong>{" "}
            {attention.map((provider) => `${provider.name} (${provider.domain})`).join(", ")}.{" "}
            <button
              type="button"
              className="btn small"
              style={{ marginLeft: 6 }}
              onClick={() => onNavigate("providers")}
            >
              Open providers
            </button>
          </Alert>
        </div>
      )}

      <div className="grid-2" style={{ marginTop: 18 }}>
        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>Provider lane setup</h2>
              <p>This add-on manages providers that are not in Music Assistant&apos;s official catalog.</p>
            </div>
            <Badge tone="violet">Custom lane</Badge>
          </div>
          <div className="checklist">
            <ChecklistRow
              ok={dockerOk}
              title="Docker socket is reachable"
              text={
                dockerOk
                  ? "The add-on can inspect the Music Assistant container."
                  : "Disable Protection mode for this add-on in Home Assistant."
              }
              action={
                !dockerOk ? (
                  <button type="button" className="btn small" onClick={() => onNavigate("settings")}>
                    Troubleshoot
                  </button>
                ) : undefined
              }
            />
            <ChecklistRow
              ok={containerOk}
              title="Music Assistant container is running"
              text={
                containerOk
                  ? `${status.container.image ?? "Music Assistant"} · Python at ${status.container.python_executable ?? "/app/venv"}`
                  : "Start the Music Assistant add-on. A running container is required to install providers."
              }
            />
            <ChecklistRow
              ok={githubOk}
              title="GitHub access is configured"
              text={
                githubOk
                  ? "Private repositories can be browsed and downloaded with your token."
                  : "Add a fine-grained read-only token to install from private repositories. Public repositories also work without one."
              }
              action={
                !githubOk ? (
                  <button type="button" className="btn small" onClick={() => onNavigate("settings")}>
                    <KeyRound size={13} /> Add token
                  </button>
                ) : undefined
              }
            />
            <ChecklistRow
              ok={firstProvider}
              title="First provider installed"
              text={
                firstProvider
                  ? `${status.providers.managed} provider${status.providers.managed === 1 ? "" : "s"} under management.`
                  : "Add a repository URL or pick a repository your token can read."
              }
              action={
                <button type="button" className="btn small primary" onClick={() => onNavigate("providers")}>
                  <CloudDownload size={13} /> Add provider
                </button>
              }
            />
          </div>
        </section>

        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>How custom installation works</h2>
              <p>The add-on owns only the provider folders it installs.</p>
            </div>
          </div>
          <div className="stack" style={{ gap: 13 }}>
            <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
              <span className="stat-icon" style={{ width: 31, height: 31, flex: "none" }}>
                <CloudDownload size={15} />
              </span>
              <div>
                <strong>1. Fetch and validate</strong>
                <p className="muted small-text" style={{ margin: "2px 0 0" }}>
                  The repository tarball is read with size limits. Only folders containing a valid
                  Music Assistant <code>manifest.json</code> are kept.
                </p>
              </div>
            </div>
            <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
              <span className="stat-icon" style={{ width: 31, height: 31, flex: "none" }}>
                <Box size={15} />
              </span>
              <div>
                <strong>2. Inject and restart once</strong>
                <p className="muted small-text" style={{ margin: "2px 0 0" }}>
                  Changed provider folders are swapped into the container, then Music Assistant is
                  restarted only when needed and not while music is playing.
                </p>
              </div>
            </div>
            <div className="row" style={{ alignItems: "flex-start", flexWrap: "nowrap" }}>
              <span className="stat-icon green" style={{ width: 31, height: 31, flex: "none" }}>
                <ShieldAlert size={15} />
              </span>
              <div>
                <strong>3. Verify and roll back on failure</strong>
                <p className="muted small-text" style={{ margin: "2px 0 0" }}>
                  After a restart the add-on checks that the provider is registered. A failed update
                  is rolled back and that version is quarantined.
                </p>
              </div>
            </div>
          </div>
        </section>
      </div>

      <div className="grid-2" style={{ marginTop: 18 }}>
        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>Providers</h2>
              <p>Latest state of every provider managed by this add-on.</p>
            </div>
            <button type="button" className="btn small ghost" onClick={() => onNavigate("providers")}>
              View all <ArrowRight size={13} />
            </button>
          </div>
          {providers.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              No providers yet. Add one from GitHub to get started.
            </p>
          ) : (
            <div className="activity-list">
              {providers.slice(0, 5).map((provider) => (
                <div key={provider.domain} className="activity-item" style={{ alignItems: "center" }}>
                  <PackageCheck size={16} className="muted" />
                  <div className="activity-main">
                    <p>
                      <strong>{provider.name}</strong>{" "}
                      <span className="muted small-text">
                        {provider.source.repository} · {provider.source.version_label}
                      </span>
                    </p>
                  </div>
                  {provider.status === "installed" && provider.update ? (
                    <Badge tone="blue">Update available</Badge>
                  ) : (
                    <StatusBadge provider={provider} />
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>Recent activity</h2>
              <p>Installations, restarts, rollbacks and configuration changes.</p>
            </div>
            <button type="button" className="btn small ghost" onClick={() => onNavigate("activity")}>
              <Activity size={13} /> View all
            </button>
          </div>
          {activity.length === 0 ? (
            <p className="muted" style={{ margin: 0 }}>
              Nothing has happened yet.
            </p>
          ) : (
            <div className="activity-list">
              {activity.slice(0, 5).map((entry) => (
                <div key={entry.id} className="activity-item">
                  <span className={`activity-dot ${entry.status}`} />
                  <div className="activity-main">
                    <p>{entry.message}</p>
                    <div className="activity-meta">
                      <span>{formatDate(entry.timestamp)}</span>
                      {entry.actor && <span>by {entry.actor}</span>}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {status.music_assistant.playing && (
        <div style={{ marginTop: 18 }}>
          <Alert tone="info">
            <PlayCircle size={16} style={{ verticalAlign: "-3px", marginRight: 6 }} />
            Music is currently playing in Music Assistant. Automatic restarts are deferred until
            playback stops; you can still force a restart from the pending banner.
          </Alert>
        </div>
      )}

      {status.reconcile.result && status.reconcile.result.action === "error" && (
        <div style={{ marginTop: 18 }}>
          <Alert tone="error">
            <strong>Last reconciliation failed:</strong> {status.reconcile.result.message}
            <div className="alert-actions">
              <button type="button" className="btn small" onClick={() => onSync(true)} disabled={syncBusy}>
                <RefreshCw size={13} /> Retry sync
              </button>
            </div>
          </Alert>
        </div>
      )}

      {!containerOk && (
        <div style={{ marginTop: 18 }} className="row muted small-text">
          <CircleAlert size={14} /> Custom provider changes need a running Music Assistant container.
        </div>
      )}

      {confirmSync && (
        <Modal
          narrow
          title="Restart Music Assistant now?"
          subtitle="Music is currently playing"
          onClose={() => setConfirmSync(false)}
          footer={
            <>
              <button type="button" className="btn" onClick={() => setConfirmSync(false)}>
                Wait until playback stops
              </button>
              <button
                type="button"
                className="btn danger"
                onClick={() => {
                  setConfirmSync(false);
                  onSync(true);
                }}
              >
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
    </>
  );
}

function ChecklistRow({
  ok,
  title,
  text,
  action,
}: {
  ok: boolean;
  title: string;
  text: string;
  action?: React.ReactNode;
}) {
  return (
    <div className="check-row">
      <span className={`check-mark ${ok ? "ok" : "bad"}`}>{ok ? "✓" : "!"}</span>
      <div style={{ flex: 1, minWidth: 0 }}>
        <strong>{title}</strong>
        <p>{text}</p>
      </div>
      {action}
    </div>
  );
}
