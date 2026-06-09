interface FunnelStageItem {
  stage?: string;
  name?: string;
  count: number;
  drop_off_pct?: number;
  pct_of_entry?: number;
}

interface Props {
  stages: FunnelStageItem[];
}

const STAGE_ICONS: Record<string, string> = {
  Entry: "🚶",
  "Zone Visit": "🛍️",
  "Billing Queue": "⏳",
  Purchase: "💳",
};

export function FunnelChart({ stages }: Props) {
  const maxCount = stages[0]?.count || 1;

  return (
    <div className="card">
      <div className="section-title">📉 Conversion Funnel</div>
      {stages.length === 0 && <div className="empty-state">No data yet</div>}
      {stages.map((s, i) => {
        const label = s.stage ?? s.name ?? `Stage ${i + 1}`;
        const pct = Math.round((s.count / maxCount) * 100);
        const dropOff = s.drop_off_pct ?? 0;
        return (
          <div key={label} className="funnel-stage">
            <div className="funnel-label">
              {STAGE_ICONS[label] ?? "▶"} {label}
            </div>
            <div className="funnel-bar-bg">
              <div className="funnel-bar-fill" style={{ width: `${pct}%` }} />
            </div>
            <div className="funnel-count">{s.count}</div>
            {dropOff > 0 && (
              <div style={{ fontSize: "0.68rem", color: "#ef4444", width: 40, textAlign: "right" }}>
                -{dropOff}%
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
