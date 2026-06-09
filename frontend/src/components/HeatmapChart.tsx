interface HeatZone {
  zone_id: string;
  normalised_score?: number;
  heat_score?: number;
  visit_count: number;
  avg_dwell_seconds?: number;
  avg_dwell_ms?: number;
  sku_zone?: string;
}

interface Props {
  zones: HeatZone[];
}

function heatColor(score: number): string {
  const h = Math.round(240 - (score / 100) * 210);
  return `hsl(${h}, 85%, 38%)`;
}

export function HeatmapChart({ zones }: Props) {
  const sorted = [...zones].sort((a, b) =>
    (b.normalised_score ?? b.heat_score ?? 0) - (a.normalised_score ?? a.heat_score ?? 0)
  );

  return (
    <div className="card">
      <div className="section-title">🗺️ Zone Heatmap</div>
      {zones.length === 0 && <div className="empty-state">No zone data yet</div>}
      <div className="heatmap-grid">
        {sorted.map((z) => {
          const score = z.normalised_score ?? z.heat_score ?? 0;
          const dwellSec = z.avg_dwell_seconds ?? (z.avg_dwell_ms ? z.avg_dwell_ms / 1000 : 0);
          return (
            <div
              key={z.zone_id}
              className="heatmap-cell"
              style={{ background: heatColor(score), opacity: 0.25 + score / 120 }}
              title={`${z.zone_id}: ${score.toFixed(0)} score, ${dwellSec.toFixed(0)}s avg dwell`}
            >
              <strong>{score.toFixed(0)}</strong>
              <span className="zone-name">{z.sku_zone ?? z.zone_id}</span>
              <span style={{ fontSize: "0.6rem", opacity: 0.8 }}>{z.visit_count} visits</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
