/**
 * useStoreSSE — subscribes to /stores/{storeId}/sse and exposes
 * live metrics, funnel, heatmap, and anomalies state.
 */
import { useState, useEffect, useRef, useCallback } from "react";

export interface StoreMetrics {
  store_id: string;
  unique_visitors: number;
  conversion_rate: number;
  queue_depth: number;
  abandonment_rate: number;
  avg_basket_value_inr?: number;
  avg_dwell_per_zone?: Array<{ zone_id: string; avg_dwell_seconds: number; visit_count: number }>;
  computed_at: string;
  // Legacy aliases (keep for backward compat)
  footfall?: number;
  active_visitors?: number;
  avg_dwell_ms?: number;
}

export interface FunnelStage {
  name: string;
  count: number;
  pct_of_entry: number;
}

export interface HeatmapZone {
  zone_id: string;
  visit_count: number;
  avg_dwell_ms: number;
  heat_score: number;
}

export interface Anomaly {
  type: string;
  severity: "low" | "medium" | "high" | "critical";
  message: string;
  detected_at: string;
}

export interface StoreEvent {
  event_id: string;
  event_type: string;
  visitor_id: string;
  zone_id?: string;
  timestamp: string;
}

export interface StoreState {
  metrics: StoreMetrics | null;
  funnel: FunnelStage[];
  heatmap: HeatmapZone[];
  anomalies: Anomaly[];
  recentEvents: StoreEvent[];
  connected: boolean;
}

const API_BASE = "";

async function fetchJSON<T>(url: string): Promise<T | null> {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    return r.json() as Promise<T>;
  } catch {
    return null;
  }
}

export function useStoreSSE(storeId: string): StoreState {
  const [metrics, setMetrics] = useState<StoreMetrics | null>(null);
  const [funnel, setFunnel] = useState<FunnelStage[]>([]);
  const [heatmap, setHeatmap] = useState<HeatmapZone[]>([]);
  const [anomalies, setAnomalies] = useState<Anomaly[]>([]);
  const [recentEvents, setRecentEvents] = useState<StoreEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const esRef = useRef<EventSource | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const fetchAll = useCallback(async () => {
    const [m, f, h, a] = await Promise.all([
      fetchJSON<{ store_id: string } & StoreMetrics>(`${API_BASE}/stores/${storeId}/metrics`),
      fetchJSON<{ stages: FunnelStage[] }>(`${API_BASE}/stores/${storeId}/funnel`),
      fetchJSON<{ zones: HeatmapZone[] }>(`${API_BASE}/stores/${storeId}/heatmap`),
      fetchJSON<{ anomalies: Anomaly[] }>(`${API_BASE}/stores/${storeId}/anomalies`),
    ]);
    if (m) setMetrics(m);
    if (f) setFunnel(f.stages);
    if (h) setHeatmap(h.zones);
    if (a) setAnomalies(a.anomalies);
  }, [storeId]);

  useEffect(() => {
    // Initial fetch
    fetchAll();

    // Poll REST endpoints every 10s as baseline
    pollRef.current = setInterval(fetchAll, 10_000);

    // SSE for live event ticker — use relative URL so Vite proxy handles it
    const url = `${API_BASE}/dashboard/stream?store_id=${storeId}`;
    const es = new EventSource(url);
    esRef.current = es;

    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);

    es.onmessage = (e: MessageEvent) => {
  try {
    const payload = JSON.parse(e.data);

    console.log("[SSE payload]", payload);

    if (payload.type === "metrics" && payload.data) {
      setMetrics(payload.data);
    }

    if (payload.type === "event") {
      if (payload.data) {
        setRecentEvents((prev) => [payload.data, ...prev].slice(0, 50));
      }
      if (payload.metrics) {
        setMetrics(payload.metrics);
      }
    }

    if (payload.funnel) setFunnel(payload.funnel);
    if (payload.heatmap) setHeatmap(payload.heatmap);
    if (payload.anomalies) setAnomalies(payload.anomalies);

  } catch (err) {
    console.error("[SSE parse error]", err);
  }
};

    return () => {
      es.close();
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [storeId, fetchAll]);

  return { metrics, funnel, heatmap, anomalies, recentEvents, connected };
}
