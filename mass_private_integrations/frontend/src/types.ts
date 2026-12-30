export type ProviderStatus =
  | "installed"
  | "pending"
  | "removing"
  | "quarantined"
  | "failed"
  | "attention";

export type RefType = "release" | "branch" | "tag" | "commit";

export interface SourceInfo {
  repository: string;
  ref_type: RefType;
  ref: string | null;
  commit_sha: string;
  version_label: string;
}

export interface UpdateInfo {
  source: SourceInfo;
  package_hash: string;
}

export interface ProviderView {
  domain: string;
  name: string;
  description: string;
  provider_type: string;
  manifest_version: string | null;
  requirements: string[];
  source: SourceInfo;
  target_hash: string | null;
  applied_hash: string | null;
  last_good_hash: string | null;
  last_good_source: SourceInfo | null;
  failed_hash: string | null;
  update: UpdateInfo | null;
  removing: boolean;
  last_error: string | null;
  consecutive_failures: number;
  retry_after: string | null;
  installed_at: string | null;
  updated_at: string;
  status: ProviderStatus;
  actual_hash: string | null;
}

export interface SyncResult {
  action: "noop" | "applied" | "deferred_playback" | "deferred_api" | "deferred_stopped" | "error";
  message: string;
  restarted: boolean;
  changed: string[];
  code?: string | null;
}

export interface Status {
  version: string;
  docker: { available: boolean; error: string | null };
  container: {
    id: string | null;
    name: string | null;
    image: string | null;
    running: boolean;
    status: string | null;
    python_executable: string | null;
    providers_dir: string | null;
  };
  music_assistant: {
    configured: boolean;
    reachable: boolean;
    verified: boolean;
    auth_error: boolean;
    mode: "disabled" | "verified" | "auth_error" | "unverified";
    error: string | null;
    url: string;
    playing: boolean;
    server_version: string | null;
    name: string | null;
  };
  providers: { managed: number; installed: number; updates: number; attention: number };
  pending: { providers: string[]; removals: string[] };
  pending_changes: boolean;
  reconcile: {
    at: string | null;
    result: SyncResult | null;
  };
  settings: { auto_check_updates: boolean; auto_apply_updates: boolean };
}

export interface Settings {
  ma_url: string;
  ma_container: string;
  auto_check_updates: boolean;
  auto_check_interval_hours: number;
  auto_apply_updates: boolean;
  reconcile_interval_seconds: number;
  health_timeout_seconds: number;
  github_token_set: boolean;
  ma_token_set: boolean;
}

export interface SettingsUpdate {
  ma_url?: string;
  ma_container?: string;
  auto_check_updates?: boolean;
  auto_check_interval_hours?: number;
  auto_apply_updates?: boolean;
  reconcile_interval_seconds?: number;
  health_timeout_seconds?: number;
  github_token?: string;
  clear_github_token?: boolean;
  ma_token?: string;
  clear_ma_token?: boolean;
}

export interface ActivityEntry {
  id: string;
  timestamp: string;
  action: string;
  target: string | null;
  status: "ok" | "error" | "info";
  message: string;
  actor: string | null;
}

export interface ProviderCandidate {
  domain: string;
  name: string;
  description: string;
  provider_type: string;
  manifest_version: string | null;
  requirements: string[];
  package_hash: string;
}

export interface InspectResponse {
  source: SourceInfo;
  providers: ProviderCandidate[];
}

export interface GitHubRepo {
  full_name: string;
  description: string | null;
  private: boolean;
  archived: boolean;
  fork: boolean;
  default_branch: string | null;
  updated_at: string | null;
}

export interface InstallPayload {
  repository: string;
  ref_type: RefType;
  ref?: string | null;
  domain: string;
  override?: boolean;
}

export interface ProviderActionResponse {
  provider: ProviderView | null;
  sync: SyncResult;
  message?: string;
}

export interface UpdateCheckResult {
  domain: string;
  update_available: boolean;
  message: string;
  error: boolean;
}
