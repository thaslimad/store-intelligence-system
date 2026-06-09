import type { StoreEvent } from "../hooks/useStoreSSE";

interface Props {
  events: StoreEvent[];
  connected: boolean;
}

export function LiveEventTicker({ events, connected }: Props) {
  return (
    <div className="card">
      <div className="section-title" style={{ display: "flex", alignItems: "center", gap: 8 }}>
        <span className={`status-dot ${connected ? "connected" : "disconnected"}`} />
        Live Events
      </div>
      <div className="event-ticker">
        {events.length === 0 && <div className="empty-state">Waiting for events…</div>}
        {events.map((e) => (
          <div key={e.event_id} className="event-item">
            <span className="event-type">{e.event_type}</span>
            <span>{e.zone_id ?? e.visitor_id?.slice(-6)}</span>
            <span className="event-time">{new Date(e.timestamp).toLocaleTimeString()}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
