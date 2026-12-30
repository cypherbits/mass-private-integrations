import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Container,
  Github,
  KeyRound,
  PlugZap,
  RefreshCw,
  Save,
  Server,
  Settings2,
} from "lucide-react";
import { api, ApiError } from "../api";
import type { Settings, SettingsUpdate, Status } from "../types";
import { Alert, Badge, ShortHash, Spinner, Switch, type ToastKind } from "../ui";

interface Props {
  settings: Settings;
  status: Status;
  notify: (kind: ToastKind, text: string) => void;
  refresh: () => Promise<void>;
}

export function SettingsPage({ settings, status, notify, refresh }: Props) {
  const [maUrl, setMaUrl] = useState(settings.ma_url);
  const [maToken, setMaToken] = useState("");
  const [clearMaToken, setClearMaToken] = useState(false);
  const [githubToken, setGithubToken] = useState("");
  const [clearGithubToken, setClearGithubToken] = useState(false);
  const [maContainer, setMaContainer] = useState(settings.ma_container);
  const [autoCheck, setAutoCheck] = useState(settings.auto_check_updates);
  const [autoApply, setAutoApply] = useState(settings.auto_apply_updates);
  const [checkHours, setCheckHours] = useState(String(settings.auto_check_interval_hours));
  const [reconcileSeconds, setReconcileSeconds] = useState(
    String(settings.reconcile_interval_seconds),
  );
  const [healthTimeout, setHealthTimeout] = useState(String(settings.health_timeout_seconds));
  const [testing, setTesting] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setMaUrl(settings.ma_url);
    setMaContainer(settings.ma_container);
    setAutoCheck(settings.auto_check_updates);
    setAutoApply(settings.auto_apply_updates);
    setCheckHours(String(settings.auto_check_interval_hours));
    setReconcileSeconds(String(settings.reconcile_interval_seconds));
    setHealthTimeout(String(settings.health_timeout_seconds));
  }, [settings]);

  async function save() {
    setError(null);
    let payload: SettingsUpdate;
    try {
      payload = {
        ma_url: maUrl,
        ma_container: maContainer || "auto",
        auto_check_updates: autoCheck,
        auto_apply_updates: autoCheck && autoApply,
        auto_check_interval_hours: parseNumberField(
          checkHours,
          "Update check interval",
          1,
          168,
        ),
        reconcile_interval_seconds: parseNumberField(
          reconcileSeconds,
          "Container check interval",
          5,
          300,
        ),
        health_timeout_seconds: parseNumberField(
          healthTimeout,
          "Health check timeout",
          15,
          300,
        ),
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : "Invalid numeric setting.";
      setError(message);
      notify("error", message);
      return;
    }
    if (maToken.trim()) payload.ma_token = maToken.trim();
    if (clearMaToken) payload.clear_ma_token = true;
    if (githubToken.trim()) payload.github_token = githubToken.trim();
    if (clearGithubToken) payload.clear_github_token = true;
    setSaving(true);
    try {
      await api.saveSettings(payload);
      setMaToken("");
      setGithubToken("");
      setClearMaToken(false);
      setClearGithubToken(false);
      notify("success", "Settings saved.");
      await refresh();
    } catch (err) {
      const message = err instanceof ApiError || err instanceof Error ? err.message : "Save failed.";
      setError(message);
      notify("error", message);
    } finally {
      setSaving(false);
    }
  }

  async function test(kind: "ma" | "github" | "docker") {
    setTesting(kind);
    setError(null);
    try {
      if (kind === "ma") {
        const result = await api.testMusicAssistant(maUrl, maToken.trim() || undefined);
        notify(
          "success",
          `Administrator access verified for ${result.name ?? "Music Assistant"}${
            result.server_version ? ` v${result.server_version}` : ""
          } (${result.provider_count} provider${result.provider_count === 1 ? "" : "s"}).`,
        );
      } else if (kind === "github") {
        const result = await api.testGitHub(githubToken.trim() || undefined);
        notify("success", `GitHub token works: signed in as ${result.login}.`);
      } else {
        const result = await api.testDocker();
        if (result.available) {
          notify(
            result.running ? "success" : "info",
            result.container
              ? `Docker is reachable. Container ${result.container} is ${result.running ? "running" : "stopped"}.`
              : "Docker is reachable, but no Music Assistant container was found.",
          );
        } else {
          notify("error", result.error ?? "Docker is not reachable.");
        }
      }
      await refresh();
    } catch (err) {
      notify("error", err instanceof Error ? err.message : "Connection test failed.");
    } finally {
      setTesting(null);
    }
  }

  return (
    <div className="stack" style={{ gap: 18 }}>
      {error && <Alert tone="error">{error}</Alert>}

      <div className="grid-2">
        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>
                <Server size={16} style={{ verticalAlign: "-3px", marginRight: 6 }} />
                Music Assistant API
              </h2>
              <p>
                Optional. A verified administrator token enables playback-aware restarts, provider
                health checks and official-catalog collision checks. Without it, installs use basic
                mode.
              </p>
            </div>
            {status.music_assistant.verified && status.music_assistant.reachable ? (
              <Badge tone="green" dot>
                Connected &amp; verified
              </Badge>
            ) : status.music_assistant.verified ? (
              <Badge tone="amber" dot>
                Unreachable — verified mode
              </Badge>
            ) : status.music_assistant.auth_error ? (
              <Badge tone="red" dot>
                Token rejected — basic mode
              </Badge>
            ) : status.music_assistant.configured ? (
              <Badge tone="amber" dot>
                Not verified — basic mode
              </Badge>
            ) : (
              <Badge dot>Not configured — basic mode</Badge>
            )}
          </div>

          <div className="field">
            <label htmlFor="ma-url">Server URL</label>
            <input
              id="ma-url"
              className="input mono"
              placeholder="http://homeassistant.local:8095"
              value={maUrl}
              onChange={(event) => setMaUrl(event.target.value)}
            />
            <span className="hint">
              The Music Assistant API listens on port 8095 (not the web UI port 8094). The add-on
              must be able to reach this address.
            </span>
          </div>

          <div className="field">
            <label htmlFor="ma-token">Long-lived admin token</label>
            <input
              id="ma-token"
              className="input"
              type="password"
              autoComplete="new-password"
              placeholder={settings.ma_token_set ? "•••••••••••••••• (saved, leave blank to keep)" : "Paste a token created by a Music Assistant administrator"}
              value={maToken}
              onChange={(event) => {
                setMaToken(event.target.value);
                if (event.target.value) setClearMaToken(false);
              }}
            />
            <span className="hint">
              Create it in Music Assistant under Settings → your user → API tokens. It needs
              administrator permissions. The add-on tests it against an authenticated endpoint;
              the public <code>info</code> endpoint alone proves nothing.
            </span>
            {settings.ma_token_set && (
              <label className="check-label" style={{ marginTop: 4 }}>
                <input
                  type="checkbox"
                  checked={clearMaToken}
                  onChange={(event) => setClearMaToken(event.target.checked)}
                />
                <span>Remove the saved Music Assistant token</span>
              </label>
            )}
          </div>

          {status.music_assistant.error && (
            <div style={{ marginTop: 12 }}>
              <Alert tone="warning">{status.music_assistant.error}</Alert>
            </div>
          )}

          <div className="row" style={{ marginTop: 14 }}>
            <button
              type="button"
              className="btn"
              onClick={() => test("ma")}
              disabled={testing !== null || (!maUrl && !settings.ma_url)}
            >
              {testing === "ma" ? <Spinner size={14} /> : <PlugZap size={14} />} Test connection
            </button>
            {status.music_assistant.playing && <Badge tone="blue">Music is playing</Badge>}
          </div>
        </section>

        <section className="card card-pad">
          <div className="card-header">
            <div>
              <h2>
                <Github size={16} style={{ verticalAlign: "-3px", marginRight: 6 }} />
                GitHub
              </h2>
              <p>Needed to browse and download private repositories, and to raise API rate limits.</p>
            </div>
            {settings.github_token_set ? (
              <Badge tone="green" dot>
                Token saved
              </Badge>
            ) : (
              <Badge dot>Public only</Badge>
            )}
          </div>

          <div className="field">
            <label htmlFor="github-token">Fine-grained personal access token</label>
            <input
              id="github-token"
              className="input"
              type="password"
              autoComplete="new-password"
              placeholder={settings.github_token_set ? "•••••••••••••••• (saved, leave blank to keep)" : "github_pat_…"}
              value={githubToken}
              onChange={(event) => {
                setGithubToken(event.target.value);
                if (event.target.value) setClearGithubToken(false);
              }}
            />
            <span className="hint">
              Repository permissions: <strong>Contents: Read-only</strong> and{" "}
              <strong>Metadata: Read-only</strong>, limited to the repositories you want to manage.
              A classic token with <code>repo</code> also works but grants more access.
            </span>
            {settings.github_token_set && (
              <label className="check-label" style={{ marginTop: 4 }}>
                <input
                  type="checkbox"
                  checked={clearGithubToken}
                  onChange={(event) => setClearGithubToken(event.target.checked)}
                />
                <span>Remove the saved GitHub token</span>
              </label>
            )}
          </div>

          <div className="row" style={{ marginTop: 14 }}>
            <button
              type="button"
              className="btn"
              onClick={() => test("github")}
              disabled={testing !== null || (!githubToken.trim() && !settings.github_token_set)}
            >
              {testing === "github" ? <Spinner size={14} /> : <KeyRound size={14} />} Test token
            </button>
          </div>

          <div style={{ marginTop: 16 }}>
            <Alert tone="info">
              Tokens are stored in <code>/data/secrets.json</code> with owner-only permissions. They
              are never returned by the API or written to the activity log, but they are included in
              Home Assistant backups of this add-on.
            </Alert>
          </div>
        </section>
      </div>

      <section className="card card-pad">
        <div className="card-header">
          <div>
            <h2>
              <Settings2 size={16} style={{ verticalAlign: "-3px", marginRight: 6 }} />
              Synchronization and updates
            </h2>
            <p>Controls how the add-on watches the container and checks GitHub for new versions.</p>
          </div>
        </div>

        <div className="toggle-row">
          <div>
            <strong>Check for updates automatically</strong>
            <p>Periodically asks GitHub for new commits or releases. Off by default.</p>
          </div>
          <Switch
            checked={autoCheck}
            onChange={(value) => {
              setAutoCheck(value);
              if (!value) setAutoApply(false);
            }}
            label="Check for updates automatically"
          />
        </div>
        <div className="toggle-row">
          <div>
            <strong>Install updates automatically</strong>
            <p>
              Only applies while music is not playing. The add-on never restarts Music Assistant
              during playback on its own.
            </p>
          </div>
          <Switch
            checked={autoApply}
            onChange={setAutoApply}
            disabled={!autoCheck}
            label="Install updates automatically"
          />
        </div>

        <div className="grid-2" style={{ marginTop: 16 }}>
          <div className="field">
            <label htmlFor="check-hours">Update check interval (hours)</label>
            <input
              id="check-hours"
              className="input"
              type="number"
              min={1}
              max={168}
              step={1}
              value={checkHours}
              onChange={(event) => setCheckHours(event.target.value)}
              disabled={!autoCheck}
            />
          </div>
          <div className="field">
            <label htmlFor="reconcile-seconds">Container check interval (seconds)</label>
            <input
              id="reconcile-seconds"
              className="input"
              type="number"
              min={5}
              max={300}
              step={1}
              value={reconcileSeconds}
              onChange={(event) => setReconcileSeconds(event.target.value)}
            />
            <span className="hint">How often the add-on notices a recreated Music Assistant container.</span>
          </div>
          <div className="field">
            <label htmlFor="health-timeout">Health check timeout (seconds)</label>
            <input
              id="health-timeout"
              className="input"
              type="number"
              min={15}
              max={300}
              step={1}
              value={healthTimeout}
              onChange={(event) => setHealthTimeout(event.target.value)}
            />
            <span className="hint">Used after a restart before a change is rolled back.</span>
          </div>
          <div className="field">
            <label htmlFor="container-name">Music Assistant container (advanced)</label>
            <input
              id="container-name"
              className="input mono"
              placeholder="auto"
              value={maContainer}
              onChange={(event) => setMaContainer(event.target.value)}
            />
            <span className="hint">Leave as <code>auto</code> unless detection picks the wrong container.</span>
          </div>
        </div>

        <div className="row" style={{ marginTop: 18 }}>
          <button type="button" className="btn primary" onClick={save} disabled={saving}>
            {saving ? <Spinner size={14} /> : <Save size={14} />} Save settings
          </button>
          <button
            type="button"
            className="btn"
            onClick={async () => {
              await refresh();
              notify("info", "Status refreshed.");
            }}
          >
            <RefreshCw size={14} /> Refresh status
          </button>
        </div>
      </section>

      <section className="card card-pad">
        <div className="card-header">
          <div>
            <h2>
              <Container size={16} style={{ verticalAlign: "-3px", marginRight: 6 }} />
              Environment
            </h2>
            <p>What the add-on sees right now inside its own container.</p>
          </div>
          <button
            type="button"
            className="btn small"
            onClick={() => test("docker")}
            disabled={testing !== null}
          >
            {testing === "docker" ? <Spinner size={13} /> : <RefreshCw size={13} />} Test Docker
          </button>
        </div>
        <div className="provider-meta">
          <span>
            Docker:{" "}
            <strong>{status.docker.available ? "reachable" : "unavailable"}</strong>
          </span>
          <span>
            Container: <strong>{status.container.name ?? "not found"}</strong>
          </span>
          <span>
            ID: <ShortHash value={status.container.id} />
          </span>
          <span>
            State: <strong>{status.container.status ?? "—"}</strong>
          </span>
          <span>
            Image: <strong>{status.container.image ?? "—"}</strong>
          </span>
          <span>
            Python: <code>{status.container.python_executable ?? "—"}</code>
          </span>
          <span>
            Providers path: <code>{status.container.providers_dir ?? "—"}</code>
          </span>
        </div>
        {status.docker.error && (
          <div style={{ marginTop: 12 }}>
            <Alert tone="error">{status.docker.error}</Alert>
          </div>
        )}
        {status.container.running && status.music_assistant.reachable && (
          <p className="muted small-text" style={{ marginBottom: 0 }}>
            <CheckCircle2 size={13} style={{ verticalAlign: "-2px", marginRight: 4 }} />
            Music Assistant API and container are both reachable. Restarts wait while music is playing.
          </p>
        )}
      </section>
    </div>
  );
}

function parseNumberField(value: string, label: string, min: number, max: number): number {
  const parsed = Number(value);
  if (!value.trim() || !Number.isFinite(parsed) || parsed < min || parsed > max) {
    throw new Error(`${label} must be a number between ${min} and ${max}.`);
  }
  return parsed;
}
