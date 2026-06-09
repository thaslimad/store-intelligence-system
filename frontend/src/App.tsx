import { useState, useEffect, useRef } from "react";
import { useStoreSSE } from "./hooks/useStoreSSE";
import { MetricCards } from "./components/MetricCards";
import { FunnelChart } from "./components/FunnelChart";
import { HeatmapChart } from "./components/HeatmapChart";
import { AnomaliesLog } from "./components/AnomaliesLog";
import { LiveEventTicker } from "./components/LiveEventTicker";
import { CameraFeed } from "./components/CameraFeed";

// Camera → store mapping (same as CameraFeed component)
const CAM_STORE_MAP: Record<string, string> = {
  CAM_1: "STORE_BLR_002",
  CAM_2: "STORE_BLR_002",
  CAM_3: "STORE_BLR_002",
  CAM_4: "ST1008",
  CAM_5: "ST1008",
};

const ALL_STORES = ["STORE_BLR_002", "ST1008"];

// API base: empty string = same origin (works with vite proxy and docker)
const API_BASE = import.meta.env.VITE_API_URL || "";

export default function App() {
  const [selectedCam, setSelectedCam] = useState("CAM_1");
  const [activeStore, setActiveStore] = useState("STORE_BLR_002");
  const [liveStoreIds, setLiveStoreIds] = useState<string[]>([]);
  const lastEventTime = useRef<Record<string, number>>({});

  const { metrics, funnel, heatmap, anomalies, recentEvents, connected } =
    useStoreSSE(activeStore);

  // Track which stores have received events in last 30s (for "LIVE" indicator on cameras)
  useEffect(() => {
    if (recentEvents.length > 0) {
      const storeId = activeStore;
      lastEventTime.current[storeId] = Date.now();
    }

    const interval = setInterval(() => {
      const now = Date.now();
      const live = Object.entries(lastEventTime.current)
        .filter(([, t]) => now - t < 30_000)
        .map(([sid]) => sid);
      setLiveStoreIds(live);
    }, 2000);

    return () => clearInterval(interval);
  }, [recentEvents, activeStore]);

  function handleCameraSelect(camId: string, storeId: string) {
    setSelectedCam(camId);
    setActiveStore(storeId);
  }

  return (
    <div className="dashboard">
      <header>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <h1>Store Intelligence</h1>
          <span style={{
            fontSize: "0.7rem",
            background: connected ? "rgba(16,185,129,0.15)" : "rgba(239,68,68,0.15)",
            color: connected ? "#10b981" : "#ef4444",
            padding: "3px 10px",
            borderRadius: 9999,
            fontWeight: 600,
          }}>
            {connected ? "● LIVE" : "○ CONNECTING"}
          </span>
        </div>

        {/* Store selector synced with camera selection */}
        <div className="store-selector">
          {ALL_STORES.map((s) => (
            <button
              key={s}
              className={`store-btn ${s === activeStore ? "active" : ""}`}
              onClick={() => {
                setActiveStore(s);
                // Also switch camera to first camera of that store
                const firstCam = Object.entries(CAM_STORE_MAP).find(([, sid]) => sid === s)?.[0];
                if (firstCam) setSelectedCam(firstCam);
              }}
            >
              {s}
            </button>
          ))}
        </div>
      </header>

      {/* === CCTV CAMERA FEED PANEL === */}
      <CameraFeed
        apiBase={API_BASE}
        selectedCam={selectedCam}
        onCameraSelect={handleCameraSelect}
        liveStoreIds={liveStoreIds}
      />

      {/* === DASHBOARD CONTEXT BANNER === */}
      <div style={{
        background: "#13131a",
        border: "1px solid #2a2a3d",
        borderRadius: 10,
        padding: "10px 16px",
        marginBottom: 20,
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        fontSize: "0.82rem",
        color: "#94a3b8",
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span>📊 Showing metrics for</span>
          <span style={{
            color: "#c4b5fd",
            fontWeight: 600,
            background: "rgba(124,58,237,0.15)",
            padding: "2px 8px",
            borderRadius: 4,
          }}>
            {activeStore}
          </span>
          <span>→ selected from</span>
          <span style={{ color: "#06b6d4", fontWeight: 600 }}>{selectedCam}</span>
        </div>
        <div>
          Click any camera thumbnail above to switch store context
        </div>
      </div>

      {/* === METRICS === */}
      <MetricCards metrics={metrics} />

      {/* === MAIN GRID === */}
      <div className="main-grid">
        <FunnelChart stages={funnel} />
        <AnomaliesLog anomalies={anomalies} />
      </div>

      <div className="main-grid">
        <HeatmapChart zones={heatmap} />
        <LiveEventTicker events={recentEvents} connected={connected} />
      </div>
    </div>
  );
}
