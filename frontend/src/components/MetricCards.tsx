import type { StoreMetrics } from "../hooks/useStoreSSE";

interface Props {
  metrics: StoreMetrics | null;
}

function fmt(n: number | undefined | null, decimals = 0): string {
  if (n === undefined || n === null) return "—";
  return decimals > 0 ? n.toFixed(decimals) : String(Math.round(n));
}

export function MetricCards({ metrics }: Props) {
  const avgDwellSec = metrics?.avg_dwell_per_zone?.length
    ? metrics.avg_dwell_per_zone.reduce((s, z) => s + z.avg_dwell_seconds, 0) /
      metrics.avg_dwell_per_zone.length
    : 0;

  const cards = [
    {
      label: "Unique Visitors",
      value: fmt(metrics?.unique_visitors ?? metrics?.footfall),
      sub: "non-staff entries",
      color: "#6c63ff",
    },
    {
      label: "Conversion",
      value: fmt((metrics?.conversion_rate ?? 0) * 100, 1) + "%",
      sub: "entry → purchase",
      color: (metrics?.conversion_rate ?? 0) > 0.3
        ? "#10b981"
        : (metrics?.conversion_rate ?? 0) > 0.1
        ? "#f59e0b"
        : "#ef4444",
    },
    {
      label: "Queue Depth",
      value: fmt(metrics?.queue_depth),
      sub: "at billing counter",
      color: (metrics?.queue_depth ?? 0) >= 5 ? "#ef4444" : "#00d4aa",
    },
    {
      label: "Abandonment",
      value: fmt((metrics?.abandonment_rate ?? 0) * 100, 1) + "%",
      sub: "queue drop-off",
      color: (metrics?.abandonment_rate ?? 0) > 0.4 ? "#ef4444" : "#94a3b8",
    },
    {
      label: "Avg Dwell",
      value: avgDwellSec > 0 ? fmt(avgDwellSec / 60, 1) + "m" : "—",
      sub: "per zone visit",
      color: "#06b6d4",
    },
    {
      label: "Avg Basket",
      value: metrics?.avg_basket_value_inr
        ? "₹" + fmt(metrics.avg_basket_value_inr)
        : "—",
      sub: "per transaction",
      color: "#10b981",
    },
  ];

  return (
    <div className="metrics-grid" style={{ marginBottom: 20 }}>
      {cards.map((c) => (
        <div key={c.label} className="card" style={{ borderTop: `3px solid ${c.color}20` }}>
          <div className="card-label">{c.label}</div>
          <div className="card-value" style={{ color: c.color }}>{c.value}</div>
          <div className="card-sub">{c.sub}</div>
        </div>
      ))}
    </div>
  );
}
