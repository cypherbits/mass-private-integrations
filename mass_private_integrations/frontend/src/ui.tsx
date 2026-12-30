import type { ReactNode } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Info,
  X,
} from "lucide-react";
import type { ProviderStatus, ProviderView } from "./types";

export type ToastKind = "success" | "error" | "info";

export interface ToastItem {
  id: number;
  kind: ToastKind;
  text: string;
}

export function Spinner({ size = 16 }: { size?: number }) {
  return (
    <svg
      className="spin"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
    >
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function Badge({
  children,
  tone = "neutral",
  dot = false,
}: {
  children: ReactNode;
  tone?: "neutral" | "green" | "amber" | "red" | "blue" | "violet";
  dot?: boolean;
}) {
  return (
    <span className={`badge ${tone === "neutral" ? "" : tone}`}>
      {dot && <span className="badge-dot" />}
      {children}
    </span>
  );
}

const STATUS_META: Record<
  ProviderStatus,
  { label: string; tone: "green" | "amber" | "red" | "blue" | "neutral" }
> = {
  installed: { label: "Installed", tone: "green" },
  pending: { label: "Restart pending", tone: "amber" },
  removing: { label: "Removal pending", tone: "amber" },
  quarantined: { label: "Version quarantined", tone: "red" },
  failed: { label: "Install failed", tone: "red" },
  attention: { label: "Needs attention", tone: "red" },
};

export function StatusBadge({ provider }: { provider: ProviderView }) {
  const meta = STATUS_META[provider.status];
  return (
    <Badge tone={meta.tone} dot>
      {meta.label}
    </Badge>
  );
}

export function providerTypeLabel(type: string): string {
  const labels: Record<string, string> = {
    music: "Music source",
    player: "Player",
    metadata: "Metadata",
    plugin: "Plugin",
    audio_analysis: "Audio analysis",
  };
  return labels[type] ?? type.replaceAll("_", " ");
}

export function ShortHash({ value }: { value: string | null | undefined }) {
  if (!value) return <span className="muted">—</span>;
  return (
    <code title={value}>{value.length > 12 ? `${value.slice(0, 8)}…${value.slice(-4)}` : value}</code>
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function Alert({
  tone = "info",
  children,
  actions,
}: {
  tone?: "info" | "warning" | "error" | "success";
  children: ReactNode;
  actions?: ReactNode;
}) {
  const icon =
    tone === "error" || tone === "warning" ? (
      <AlertTriangle size={17} />
    ) : tone === "success" ? (
      <CheckCircle2 size={17} />
    ) : (
      <Info size={17} />
    );
  return (
    <div className={`alert ${tone}`} role={tone === "error" ? "alert" : undefined}>
      {icon}
      <div className="alert-body">
        {children}
        {actions && <div className="alert-actions">{actions}</div>}
      </div>
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  disabled = false,
  label,
}: {
  checked: boolean;
  onChange: (value: boolean) => void;
  disabled?: boolean;
  label: string;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      className={`switch ${checked ? "on" : ""}`}
      onClick={() => onChange(!checked)}
    />
  );
}

export function Modal({
  title,
  subtitle,
  onClose,
  children,
  footer,
  narrow = false,
}: {
  title: string;
  subtitle?: string;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  narrow?: boolean;
}) {
  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className={`modal ${narrow ? "narrow" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <div style={{ flex: 1, minWidth: 0 }}>
            <h2>{title}</h2>
            {subtitle && <p>{subtitle}</p>}
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={17} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>
  );
}

export function Toasts({ items, onDismiss }: { items: ToastItem[]; onDismiss: (id: number) => void }) {
  return (
    <div className="toasts" aria-live="polite">
      {items.map((item) => (
        <div key={item.id} className={`toast ${item.kind === "info" ? "" : item.kind}`}>
          <span style={{ flex: 1 }}>{item.text}</span>
          <button
            type="button"
            onClick={() => onDismiss(item.id)}
            aria-label="Dismiss notification"
            style={{ background: "none", border: 0, color: "inherit", cursor: "pointer", padding: 0 }}
          >
            <X size={15} />
          </button>
        </div>
      ))}
    </div>
  );
}

export function syncMessage(kind: "success" | "error" | "info", text: string): ToastItem {
  return { id: Date.now() + Math.random(), kind, text };
}
