// frontend/src/components/CameraFeed.tsx
import { useState, useEffect, useRef } from "react";

interface CamConfig {
  cam_id: string;
  label: string;
  zone: string;
  store_id: string;
  type: "entry" | "floor" | "billing";
  color: string;
}

const CAM_CONFIG: CamConfig[] = [
  { cam_id: "CAM_1", label: "Main Entrance",    zone: "ENTRY_THRESHOLD",  store_id: "STORE_BLR_002", type: "entry",   color: "#00dc64" },
  { cam_id: "CAM_2", label: "Main Floor",       zone: "SKINCARE",         store_id: "STORE_BLR_002", type: "floor",   color: "#b43cff" },
  { cam_id: "CAM_3", label: "Billing Counter",  zone: "BILLING_COUNTER",  store_id: "STORE_BLR_002", type: "billing", color: "#008cff" },
  { cam_id: "CAM_4", label: "Secondary Entry",  zone: "ENTRY_THRESHOLD",  store_id: "ST1008",        type: "entry",   color: "#00dc64" },
  { cam_id: "CAM_5", label: "Billing Queue",    zone: "BILLING_QUEUE",    store_id: "ST1008",        type: "billing", color: "#0050dc" },
];

const TYPE_BADGE: Record<string, string> = {
  entry:   "ENTRY/EXIT",
  floor:   "FLOOR",
  billing: "BILLING",
};

interface Props {
  apiBase: string;
  selectedCam: string;
  onCameraSelect: (camId: string, storeId: string) => void;
  liveStoreIds: string[];   // which store_ids have received events in last 30s
}

export function CameraFeed({ apiBase, selectedCam, onCameraSelect, liveStoreIds }: Props) {
  const mainVideoRef = useRef<HTMLVideoElement>(null);
  const [mainError, setMainError] = useState(false);

  const activeCam = CAM_CONFIG.find(c => c.cam_id === selectedCam) ?? CAM_CONFIG[0];

  // When selected camera changes, reload main video
  useEffect(() => {
    setMainError(false);
    if (mainVideoRef.current) {
      mainVideoRef.current.load();
      mainVideoRef.current.play().catch(() => {});
    }
  }, [selectedCam]);

  return (
    <div style={{
      background: "#0d0d18",
      border: "1px solid #2a2a3d",
      borderRadius: 16,
      overflow: "hidden",
      marginBottom: 24,
    }}>
      {/* Header */}
      <div style={{
        padding: "16px 20px",
        borderBottom: "1px solid #2a2a3d",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        background: "#13131a",
      }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <span style={{ fontSize: 18 }}>📹</span>
          <span style={{ fontWeight: 700, fontSize: "1rem", color: "#e2e8f0" }}>
            CCTV Command Center
          </span>
          <span style={{
            fontSize: "0.7rem",
            background: "rgba(124,58,237,0.15)",
            color: "#7c3aed",
            padding: "2px 8px",
            borderRadius: 9999,
            fontWeight: 600,
            letterSpacing: "0.05em",
          }}>
            {CAM_CONFIG.length} CAMERAS
          </span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.8rem", color: "#94a3b8" }}>
          <span style={{
            width: 8, height: 8, borderRadius: "50%",
            background: "#10b981",
            display: "inline-block",
            animation: "pulse 2s infinite",
          }} />
          Click a camera to update dashboard
        </div>
      </div>

      <div style={{ display: "flex", gap: 0 }}>
        {/* LEFT: Main selected camera big view */}
        <div style={{ flex: "0 0 62%", position: "relative", background: "#000", minHeight: 320 }}>
          {!mainError ? (
            <video
              ref={mainVideoRef}
              src={`${apiBase}/video/${selectedCam}`}
              autoPlay
              muted
              loop
              playsInline
              style={{ width: "100%", height: "100%", objectFit: "cover", display: "block", minHeight: 320 }}
              onError={() => setMainError(true)}
            />
          ) : (
            <div style={{
              width: "100%", minHeight: 320,
              display: "flex", flexDirection: "column",
              alignItems: "center", justifyContent: "center",
              background: "#0d0d18", color: "#4a4a6a", gap: 12,
            }}>
              <span style={{ fontSize: 48 }}>📷</span>
              <div style={{ fontWeight: 600, fontSize: "0.9rem" }}>Feed unavailable</div>
              <div style={{ fontSize: "0.75rem", color: "#3a3a5a" }}>
                Place video files in <code>data/camera_clips/</code>
              </div>
            </div>
          )}

          {/* Overlay: camera info */}
          <div style={{
            position: "absolute", top: 0, left: 0, right: 0,
            background: "linear-gradient(to bottom, rgba(0,0,0,0.75) 0%, transparent 100%)",
            padding: "14px 16px",
            display: "flex", alignItems: "flex-start", justifyContent: "space-between",
          }}>
            <div>
              <div style={{
                display: "inline-flex", alignItems: "center", gap: 6,
                background: "rgba(0,0,0,0.5)", borderRadius: 6,
                padding: "4px 10px", marginBottom: 6,
              }}>
                <span style={{
                  width: 7, height: 7, borderRadius: "50%",
                  background: "#ff4444",
                  display: "inline-block",
                  animation: "pulse 1.5s infinite",
                }} />
                <span style={{ color: "#fff", fontSize: "0.7rem", fontWeight: 700, letterSpacing: "0.08em" }}>
                  LIVE · {activeCam.cam_id}
                </span>
              </div>
              <div style={{ color: "#fff", fontWeight: 700, fontSize: "1.1rem", textShadow: "0 1px 4px rgba(0,0,0,0.8)" }}>
                {activeCam.label}
              </div>
              <div style={{ color: "rgba(255,255,255,0.7)", fontSize: "0.8rem" }}>
                {activeCam.store_id} · Zone: {activeCam.zone}
              </div>
            </div>
            <div style={{
              background: activeCam.color + "30",
              border: `1px solid ${activeCam.color}`,
              color: activeCam.color,
              borderRadius: 6,
              padding: "3px 10px",
              fontSize: "0.7rem",
              fontWeight: 700,
              letterSpacing: "0.06em",
            }}>
              {TYPE_BADGE[activeCam.type]}
            </div>
          </div>

          {/* Bottom overlay: store badge */}
          <div style={{
            position: "absolute", bottom: 0, left: 0, right: 0,
            background: "linear-gradient(to top, rgba(0,0,0,0.8) 0%, transparent 100%)",
            padding: "12px 16px",
            display: "flex", alignItems: "center", gap: 8,
          }}>
            <span style={{ fontSize: "0.75rem", color: "rgba(255,255,255,0.6)" }}>
              Dashboard showing:
            </span>
            <span style={{
              background: "rgba(124,58,237,0.3)",
              border: "1px solid #7c3aed",
              color: "#c4b5fd",
              borderRadius: 4,
              padding: "2px 8px",
              fontSize: "0.75rem",
              fontWeight: 600,
            }}>
              {activeCam.store_id}
            </span>
          </div>
        </div>

        {/* RIGHT: Thumbnail grid of all 5 cameras */}
        <div style={{
          flex: "0 0 38%",
          display: "grid",
          gridTemplateColumns: "1fr 1fr",
          gridTemplateRows: "repeat(3, auto)",
          gap: 2,
          background: "#090910",
          padding: 2,
        }}>
          {CAM_CONFIG.map((cam, idx) => (
            <CameraThumbnail
              key={cam.cam_id}
              cam={cam}
              apiBase={apiBase}
              isSelected={cam.cam_id === selectedCam}
              isLive={liveStoreIds.includes(cam.store_id)}
              onClick={() => onCameraSelect(cam.cam_id, cam.store_id)}
              // Make CAM_5 span full width (5th item in 2-col grid)
              style={idx === 4 ? { gridColumn: "1 / -1" } : {}}
            />
          ))}
        </div>
      </div>
    </div>
  );
}

interface ThumbProps {
  cam: CamConfig;
  apiBase: string;
  isSelected: boolean;
  isLive: boolean;
  onClick: () => void;
  style?: React.CSSProperties;
}

function CameraThumbnail({ cam, apiBase, isSelected, isLive, onClick, style }: ThumbProps) {
  const [error, setError] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);

  // Pause thumbnails that aren't selected to save bandwidth, play selected one
  useEffect(() => {
    if (!videoRef.current) return;
    if (isSelected) {
      videoRef.current.play().catch(() => {});
    } else {
      // Thumbnails play at low rate (paused most of the time, seek to show preview)
      videoRef.current.currentTime = Math.random() * 10;
    }
  }, [isSelected]);

  return (
    <div
      onClick={onClick}
      style={{
        position: "relative",
        cursor: "pointer",
        background: "#000",
        overflow: "hidden",
        aspectRatio: "16/9",
        border: isSelected
          ? `2px solid ${cam.color}`
          : "2px solid transparent",
        transition: "border-color 0.2s, transform 0.15s",
        transform: isSelected ? "scale(1.0)" : "scale(0.98)",
        ...style,
      }}
    >
      {!error ? (
        <video
          ref={videoRef}
          src={`${apiBase}/video/${cam.cam_id}`}
          muted
          loop
          playsInline
          preload="metadata"
          style={{ width: "100%", height: "100%", objectFit: "cover", display: "block" }}
          onError={() => setError(true)}
        />
      ) : (
        <div style={{
          width: "100%", height: "100%",
          display: "flex", flexDirection: "column",
          alignItems: "center", justifyContent: "center",
          background: "#0d0d18", gap: 4,
          minHeight: 90,
        }}>
          <span style={{ fontSize: 24, opacity: 0.4 }}>📷</span>
          <span style={{ fontSize: "0.6rem", color: "#3a3a5a" }}>{cam.cam_id}</span>
        </div>
      )}

      {/* Dark gradient overlay */}
      <div style={{
        position: "absolute", inset: 0,
        background: "linear-gradient(to top, rgba(0,0,0,0.7) 0%, transparent 60%)",
        pointerEvents: "none",
      }} />

      {/* Top: LIVE indicator */}
      <div style={{
        position: "absolute", top: 6, left: 6,
        display: "flex", alignItems: "center", gap: 4,
        background: "rgba(0,0,0,0.55)",
        borderRadius: 4, padding: "2px 6px",
      }}>
        <span style={{
          width: 5, height: 5, borderRadius: "50%",
          background: isLive ? "#10b981" : "#ff4444",
          display: "inline-block",
          animation: "pulse 2s infinite",
        }} />
        <span style={{ color: "#fff", fontSize: "0.6rem", fontWeight: 700 }}>
          {isLive ? "LIVE" : "●REC"}
        </span>
      </div>

      {/* Top right: selected indicator */}
      {isSelected && (
        <div style={{
          position: "absolute", top: 6, right: 6,
          background: cam.color,
          borderRadius: 4,
          padding: "2px 6px",
          fontSize: "0.6rem",
          fontWeight: 700,
          color: "#fff",
        }}>
          ACTIVE
        </div>
      )}

      {/* Bottom: camera label */}
      <div style={{
        position: "absolute", bottom: 0, left: 0, right: 0,
        padding: "6px 8px",
      }}>
        <div style={{ color: "#fff", fontSize: "0.7rem", fontWeight: 600, lineHeight: 1.2 }}>
          {cam.cam_id} · {cam.label}
        </div>
        <div style={{
          color: cam.color,
          fontSize: "0.6rem",
          opacity: 0.9,
        }}>
          {cam.store_id}
        </div>
      </div>

      {/* Selected border glow */}
      {isSelected && (
        <div style={{
          position: "absolute", inset: 0,
          boxShadow: `inset 0 0 0 2px ${cam.color}`,
          pointerEvents: "none",
          borderRadius: 0,
        }} />
      )}
    </div>
  );
}
