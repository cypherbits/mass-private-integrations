import type {
  ActivityEntry,
  GitHubRepo,
  InspectResponse,
  InstallPayload,
  ProviderActionResponse,
  ProviderView,
  Settings,
  SettingsUpdate,
  Status,
  SyncResult,
  UpdateCheckResult,
} from "./types";

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status: number, code: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...(init?.headers ?? {}),
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError("The add-on backend is not reachable.", 0, "network");
  }
  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = null;
    }
  }
  if (!response.ok) {
    throw new ApiError(
      errorDetail(payload, response.status),
      response.status,
      errorCode(payload),
    );
  }
  return payload as T;
}

function errorCode(payload: unknown): string {
  if (payload && typeof payload === "object" && "code" in payload) {
    const code = (payload as { code?: unknown }).code;
    if (typeof code === "string" && code) return code;
  }
  return "error";
}

// FastAPI can answer with a string detail or with the default validation array.
// Everything the UI shows must be a string; rendering an array would crash React.
function errorDetail(payload: unknown, status: number): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) {
    return `Request failed with HTTP ${status}.`;
  }
  const detail = (payload as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const parts = detail
      .map((item) => {
        if (!item || typeof item !== "object") return String(item);
        const entry = item as { loc?: unknown; msg?: unknown };
        const location = Array.isArray(entry.loc)
          ? entry.loc.filter((part) => !["body", "query", "path"].includes(String(part))).join(".")
          : "";
        const message = typeof entry.msg === "string" ? entry.msg : "Invalid value";
        return location ? `${location}: ${message}` : message;
      })
      .filter(Boolean);
    if (parts.length) return parts.join("; ");
  }
  return `Request failed with HTTP ${status}.`;
}

export const api = {
  status: () => request<Status>("api/status"),
  providers: () => request<ProviderView[]>("api/providers"),
  activity: () => request<ActivityEntry[]>("api/activity?limit=150"),
  settings: () => request<Settings>("api/settings"),
  saveSettings: (update: SettingsUpdate) =>
    request<Settings>("api/settings", { method: "PUT", body: JSON.stringify(update) }),
  testGitHub: (token?: string) =>
    request<{ login: string; name: string | null }>("api/settings/test/github", {
      method: "POST",
      body: JSON.stringify({ token: token || null }),
    }),
  testMusicAssistant: (url?: string, token?: string) =>
    request<{
      server_version: string | null;
      name: string | null;
      verified: boolean;
      provider_count: number;
    }>("api/settings/test/ma", {
      method: "POST",
      body: JSON.stringify({ url: url || null, token: token || null }),
    }),
  testDocker: () =>
    request<{ available: boolean; error: string | null; container: string | null; running: boolean }>(
      "api/settings/test/docker",
      { method: "POST" },
    ),
  repositories: (query = "") =>
    request<GitHubRepo[]>(`api/github/repositories?query=${encodeURIComponent(query)}`),
  inspect: (repository: string, refType: string, ref?: string) =>
    request<InspectResponse>("api/providers/inspect", {
      method: "POST",
      body: JSON.stringify({ repository, ref_type: refType, ref: ref || null }),
    }),
  install: (payload: InstallPayload) =>
    request<ProviderActionResponse>("api/providers/install", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  checkAllUpdates: () =>
    request<{ results: UpdateCheckResult[] }>("api/providers/check-updates", { method: "POST" }),
  checkUpdate: (domain: string) =>
    request<UpdateCheckResult>(`api/providers/${encodeURIComponent(domain)}/check-update`, {
      method: "POST",
    }),
  updateProvider: (domain: string, force = false) =>
    request<ProviderActionResponse>(
      `api/providers/${encodeURIComponent(domain)}/update${force ? "?force=true" : ""}`,
      { method: "POST" },
    ),
  removeProvider: (domain: string) =>
    request<ProviderActionResponse>(`api/providers/${encodeURIComponent(domain)}/remove`, {
      method: "POST",
    }),
  sync: (force: boolean) =>
    request<SyncResult>("api/sync", { method: "POST", body: JSON.stringify({ force }) }),
};
