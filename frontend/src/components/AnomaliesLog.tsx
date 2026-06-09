interface AnomalyItem {
  anomaly_id?: string;
  anomaly_type?: string;
  type?: string;
  severity: string;
  description?: string;
  message?: string;
  suggested_action?: string;
  detected_at: string;
  zone_id?: string;
}

interface Props {
  anomalies: AnomalyItem[];
}

export function AnomaliesLog({ anomalies }: Props) {
  return (
    <div className="card">
      <div className="section-title">
        🚨 Active Anomalies
        {anomalies.length > 0 && (
          <span style={{
            marginLeft: 8,
            background: "rgba(239,68,68,0.15)",
            color: "#ef4444",
            borderRadius: 9999,
            padding: "1px 7px",
            fontSize: "0.7rem",
            fontWeight: 700,
          }}>
            {anomalies.length}
          </span>
        )}
      </div>
      {anomalies.length === 0 && (
        <div className="empty-state">✅ No anomalies detected</div>
      )}
      {anomalies.map((a, i) => (
        <div key={a.anomaly_id ?? i} className="anomaly-item">
          <span className={`severity-badge severity-${a.severity}`}>
            {a.severity}
          </span>
          <div style={{ flex: 1 }}>
            <div className="anomaly-msg" style={{ fontWeight: 600, fontSize: "0.78rem" }}>
              {a.anomaly_type ?? a.type}
            </div>
            <div className="anomaly-msg">
              {a.description ?? a.message}
            </div>
            {a.suggested_action && (
              <div style={{ fontSize: "0.72rem", color: "#06b6d4", marginTop: 3 }}>
                💡 {a.suggested_action}
              </div>
            )}
            <div className="anomaly-time">
              {a.zone_id ? `Zone: ${a.zone_id} · ` : ""}
              {new Date(a.detected_at).toLocaleTimeString()}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
