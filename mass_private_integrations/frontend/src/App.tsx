import { useCallback, useEffect, useState } from "react";
import {
  Activity as ActivityIcon,
  Boxes,
  Github,
  LayoutDashboard,
  RefreshCw,
  Settings as SettingsIcon,
  ShieldCheck,
  Sparkles,
  Terminal,
} from "lucide-react";
import { api } from "./api";
import type { ActivityEntry, ProviderView, Settings, Status, SyncResult } from "./types";
import { ActivityPage } from "./pages/Activity";
import { DashboardPage } from "./pages/Dashboard";
import { ProvidersPage } from "./pages/Providers";
import { SettingsPage } from "./pages/Settings";
import { Alert, Spinner, Toasts, type ToastItem, type ToastKind } from "./ui";

type Page = "overview" | "providers" | "activity" | "settings";

const PAGES: Page[] = ["overview", "providers", "activity", "settings"];

function pageFromHash(): Page {
  const candidate = window.location.hash.replace(/^#\/?/, "") as Page;
  return PAGES.includes(candidate) ? candidate : "overview";
}

const PAGE_META: Record<Page, { title: string; subtitle: string }> = {
  overview: {
    title: "Overview",
    subtitle: "Custom Music Assistant providers from GitHub, managed independently of the official catalog.",
  },
  providers: {
    title: "Providers",
    subtitle: "Install, update and remove providers that are not in Music Assistant's official community catalog.",
  },
  activity: {
    title: "Activity",
    subtitle: "What the add-on changed in Music Assistant and when.",
  },
  settings: {
    title: "Settings",
    subtitle: "Connections, tokens and how the add-on checks for updates and restarts Music Assistant.",
  },
};

export default function App() {
  const [page, setPage] = useState<Page>(pageFromHash);
  const [status, setStatus] = useState<Status | null>(null);
  const [providers, setProviders] = useState<ProviderView[]>([]);
  const [activity, setActivity] = useState<ActivityEntry[]>([]);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [syncBusy, setSyncBusy] = useState(false);

  const navigate = useCallback((next: Page) => {
    setPage(next);
    if (window.location.hash !== `#${next}`) {
      window.history.replaceState(null, "", `#${next}`);
    }
  }, []);

  useEffect(() => {
    const onHashChange = () => setPage(pageFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const notify = useCallback((kind: ToastKind, text: string) => {
    const id = Date.now() + Math.floor(Math.random() * 1000);
    setToasts((current) => [...current.slice(-3), { id, kind, text }]);
    window.setTimeout(() => {
      setToasts((current) => current.filter((item) => item.id !== id));
    }, 6500);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [nextStatus, nextProviders, nextActivity, nextSettings] = await Promise.all([
        api.status(),
        api.providers(),
        api.activity(),
        api.settings(),
      ]);
      setStatus(nextStatus);
      setProviders(nextProviders);
      setActivity(nextActivity);
      setSettings(nextSettings);
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load the add-on data.");
    }
  }, []);

  // Polling deliberately skips /api/settings so the Settings form is not reset
  // while the user is typing. Settings are reloaded on first load and after save.
  const refreshLive = useCallback(async () => {
    try {
      const [nextStatus, nextProviders, nextActivity] = await Promise.all([
        api.status(),
        api.providers(),
        api.activity(),
      ]);
      setStatus(nextStatus);
      setProviders(nextProviders);
      setActivity(nextActivity);
      setLoadError(null);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Could not load the add-on data.");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => {
      void refreshLive();
    }, 6000);
    return () => window.clearInterval(timer);
  }, [refresh, refreshLive]);

  async function handleSync(force: boolean) {
    setSyncBusy(true);
    try {
      const result: SyncResult = await api.sync(force);
      const kind: ToastKind =
        result.action === "error" ? "error" : result.action === "applied" ? "success" : "info";
      notify(kind, result.message);
      await refresh();
    } catch (error) {
      notify("error", error instanceof Error ? error.message : "Synchronization failed.");
    } finally {
      setSyncBusy(false);
    }
  }

  if (!status || !settings) {
    return (
      <div className="loading-screen">
        <Spinner size={26} />
        <span>{loadError ?? "Loading MASS Private Integrations…"}</span>
        {loadError && (
          <button type="button" className="btn" onClick={() => void refresh()}>
            Retry
          </button>
        )}
      </div>
    );
  }

  const navItems: { id: Page; label: string; icon: React.ReactNode; count?: number; attention?: boolean }[] = [
    { id: "overview", label: "Overview", icon: <LayoutDashboard size={17} /> },
    {
      id: "providers",
      label: "Providers",
      icon: <Boxes size={17} />,
      count: status.providers.managed || undefined,
      attention: status.providers.attention > 0 || status.pending_changes,
    },
    { id: "activity", label: "Activity", icon: <ActivityIcon size={17} /> },
    { id: "settings", label: "Settings", icon: <SettingsIcon size={17} /> },
  ];

  const meta = PAGE_META[page];

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">
            <Sparkles size={20} />
          </span>
          <div>
            <div className="brand-name">MASS Private</div>
            <div className="brand-sub">Integrations</div>
          </div>
        </div>

        <nav className="nav" aria-label="Main navigation">
          <span className="nav-label">Workspace</span>
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`nav-item ${page === item.id ? "active" : ""}`}
              onClick={() => navigate(item.id)}
              aria-current={page === item.id ? "page" : undefined}
            >
              {item.icon}
              {item.label}
              {item.count !== undefined && (
                <span className={`count ${item.attention ? "attention" : ""}`}>{item.count}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="health-pill">
            <span className={`dot ${status.docker.available ? "ok" : "bad"}`} />
            Docker
            <small>{status.docker.available ? "connected" : "unavailable"}</small>
          </div>
          <div className="health-pill">
            <span
              className={`dot ${
                status.container.running ? "ok" : status.container.id ? "bad" : ""
              }`}
            />
            Music Assistant
            <small>
              {status.container.running
                ? status.music_assistant.verified
                  ? status.music_assistant.reachable
                    ? "verified"
                    : "API waiting"
                  : status.music_assistant.auth_error
                    ? "token error"
                    : "basic mode"
                : status.container.id
                  ? "stopped"
                  : "not found"}
            </small>
          </div>
          <div className="health-pill">
            <Github size={13} />
            GitHub
            <small>{settings.github_token_set ? "token saved" : "public only"}</small>
          </div>
          <div className="sidebar-version">
            <ShieldCheck size={12} style={{ verticalAlign: "-2px", marginRight: 4 }} />
            v{status.version} · custom provider lane
          </div>
        </div>
      </aside>

      <main className="main">
        <div className="main-inner">
          <header className="topbar">
            <div>
              <h1>{meta.title}</h1>
              <p>{meta.subtitle}</p>
            </div>
            <div className="topbar-actions">
              <button
                type="button"
                className="btn ghost"
                onClick={() => void refresh()}
                title="Reload status"
              >
                <RefreshCw size={15} />
              </button>
              <button type="button" className="btn" onClick={() => navigate("settings")}>
                <Terminal size={15} /> Connections
              </button>
            </div>
          </header>

          {loadError && (
            <div style={{ marginBottom: 16 }}>
              <Alert tone="error">
                {loadError} Showing the last known state; some information may be out of date.
              </Alert>
            </div>
          )}

          {page === "overview" && (
            <DashboardPage
              status={status}
              providers={providers}
              activity={activity}
              settings={settings}
              syncBusy={syncBusy}
              onSync={(force) => void handleSync(force)}
              onNavigate={navigate}
            />
          )}
          {page === "providers" && (
            <ProvidersPage
              providers={providers}
              status={status}
              settings={settings}
              notify={notify}
              refresh={refresh}
            />
          )}
          {page === "activity" && <ActivityPage activity={activity} onRefresh={() => void refresh()} />}
          {page === "settings" && (
            <SettingsPage
              settings={settings}
              status={status}
              notify={notify}
              refresh={refresh}
            />
          )}
        </div>
      </main>

      <Toasts
        items={toasts}
        onDismiss={(id) => setToasts((current) => current.filter((item) => item.id !== id))}
      />
    </div>
  );
}
