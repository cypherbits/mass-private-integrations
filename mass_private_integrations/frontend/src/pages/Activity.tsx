import { RefreshCw } from "lucide-react";
import type { ActivityEntry } from "../types";
import { Badge, formatDate } from "../ui";

export function ActivityPage({
  activity,
  onRefresh,
}: {
  activity: ActivityEntry[];
  onRefresh: () => void;
}) {
  return (
    <section className="card card-pad">
      <div className="card-header">
        <div>
          <h2>Operation history</h2>
          <p>Newest first. Tokens are never written to this log.</p>
        </div>
        <button type="button" className="btn small" onClick={onRefresh}>
          <RefreshCw size={13} /> Refresh
        </button>
      </div>
      {activity.length === 0 ? (
        <p className="muted" style={{ margin: 0 }}>
          No operations recorded yet.
        </p>
      ) : (
        <div className="activity-list">
          {activity.map((entry) => (
            <div key={entry.id} className="activity-item">
              <span className={`activity-dot ${entry.status}`} />
              <div className="activity-main">
                <p>{entry.message}</p>
                <div className="activity-meta">
                  <Badge tone={entry.status === "ok" ? "green" : entry.status === "error" ? "red" : "neutral"}>
                    {entry.action}
                  </Badge>
                  {entry.target && <code>{entry.target}</code>}
                  <span>{formatDate(entry.timestamp)}</span>
                  {entry.actor && <span>by {entry.actor}</span>}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
