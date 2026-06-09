"""
app/main.py — FastAPI application entrypoint.

Features:
  - Structured JSON logging with trace_id and latency
  - Graceful DB error handling (503 with structured body)
  - Idempotent event ingestion
  - CORS enabled for dashboard/frontend access
  - Request ID propagation
  - Live SSE dashboard
  - Simulation manager for replaying events
  - HTTP range-request video streaming for CCTV camera feeds
"""

import os
import json
import time
import uuid
import logging
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

import httpx
import uvicorn
from fastapi import FastAPI, Depends, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from app.database import get_db, init_db, check_db_health, get_db_context
from app.models import (
    IngestBatch, IngestResponse, StoreMetrics,
    FunnelResponse, HeatmapResponse, AnomaliesResponse, HealthResponse,
    EventIn, Event,
)
from app.ingestion import ingest_events, ingest_pos_transactions
from app.metrics import get_store_metrics
from app.funnel import get_store_funnel
from app.anomalies import get_store_anomalies
from app.health import get_health
from app.heatmap import get_store_heatmap
from app.dashboard import router as dashboard_router, broadcast_update

# ─── Video config ──────────────────────────────────────────────────────────────

_LOCAL_VIDEO_DIR = Path(os.getenv("VIDEO_DIR", "dataset"))
_BUNDLED_CLIPS_DIR = Path("data")

CAMERA_REGISTRY_MAP = {
    "CAM_1": ("CAM 1.mp4", "CAM_1.mp4"),
    "CAM_2": ("CAM 2.mp4", "CAM_2.mp4"),
    "CAM_3": ("CAM 3.mp4", "CAM_3.mp4"),
    "CAM_4": ("CAM 4.mp4", "CAM_4.mp4"),
    "CAM_5": ("CAM 5.mp4", "CAM_5.mp4"),
}


def _resolve_video_path(cam_id: str):
    entry = CAMERA_REGISTRY_MAP.get(cam_id.upper())
    if not entry:
        return None
    local_name, bundled_name = entry
    local_path = _LOCAL_VIDEO_DIR / local_name
    if local_path.exists():
        return local_path
    bundled_path = _BUNDLED_CLIPS_DIR / bundled_name
    if bundled_path.exists():
        return bundled_path
    return None


# ─── Logging ───────────────────────────────────────────────────────────────────

class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        log_dict = {
            "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("trace_id", "store_id", "endpoint", "latency_ms", "status_code", "event_count"):
            if hasattr(record, key):
                log_dict[key] = getattr(record, key)
        return json.dumps(log_dict)


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    root_logger = logging.getLogger()
    root_logger.handlers = [handler]
    root_logger.setLevel(logging.INFO)


setup_logging()
log = logging.getLogger("store.api")


# ─── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("Starting Store Intelligence API...")
    init_db()

    pos_path_env = os.getenv("POS_CSV_PATH")
    with get_db_context() as db:
        data_dir = "data"
        if os.path.exists(data_dir):
            for filename in os.listdir(data_dir):
                if filename.endswith(".csv"):
                    csv_path = os.path.join(data_dir, filename)
                    log.info(f"Ingesting POS transactions from {csv_path}...")
                    ingest_pos_transactions(csv_path, db)

        if pos_path_env and os.path.exists(pos_path_env):
            abs_pos_env = os.path.abspath(pos_path_env)
            abs_data_dir = os.path.abspath(data_dir)
            if not abs_pos_env.startswith(abs_data_dir):
                log.info(f"Ingesting extra POS from env path: {pos_path_env}...")
                ingest_pos_transactions(pos_path_env, db)

    log.info("API ready.")

    # Serve React frontend if built
    frontend_dist = Path("frontend/dist")
    if frontend_dist.exists():
        app.mount("/app", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")
        log.info(f"Serving React frontend from {frontend_dist}")

    yield
    log.info("Shutting down.")


# ─── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Store Intelligence API",
    description="Real-time retail store analytics from CCTV detection pipeline",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dashboard_router)


# ─── Middleware ────────────────────────────────────────────────────────────────

@app.middleware("http")
async def db_error_middleware(request: Request, call_next):
    try:
        return await call_next(request)
    except Exception as e:
        if "OperationalError" in type(e).__name__ or "DatabaseError" in type(e).__name__:
            return JSONResponse(
                status_code=503,
                content={"error": "database_unavailable", "message": "Database is temporarily unavailable. Please retry."},
            )
        raise


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    trace_id = str(uuid.uuid4())[:8]
    request.state.trace_id = trace_id
    start = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    log.info(
        f"{request.method} {request.url.path} → {response.status_code}",
        extra={"trace_id": trace_id, "latency_ms": latency_ms, "status_code": response.status_code},
    )
    response.headers["X-Trace-Id"] = trace_id
    return response


# ─── Simulation Manager ────────────────────────────────────────────────────────

class SimulationManager:
    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self.speed = 1.0

    def stop(self):
        if self._task and not self._task.done():
            self._task.cancel()

    def start(self, speed: float):
        self.stop()
        self.speed = speed
        self._task = asyncio.create_task(self._run())

    def set_speed(self, speed: float):
        self.speed = speed

    async def _run(self):
        try:
            with get_db_context() as db:
                db.query(Event).delete()
            await broadcast_update({"type": "reset", "store_id": "ALL", "data": None})
            log.info("Simulation: cleared database.")
        except Exception as e:
            log.error(f"Simulation clear failed: {e}")
            return

        events_path = Path("data/events.jsonl")
        if not events_path.exists():
            events_path = Path("outputs/events.jsonl")
        if not events_path.exists():
            log.error("No events.jsonl found for simulation.")
            return

        events = []
        with open(events_path, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    events.append(json.loads(line))

        events.sort(key=lambda e: e.get("timestamp", ""))
        if not events:
            return

        first_ts = datetime.fromisoformat(events[0]["timestamp"].replace("Z", "+00:00"))
        prev_ts = first_ts

        log.info(f"Simulation: replaying {len(events)} events at {self.speed}x speed")
        for event in events:
            try:
                event_ts = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
                delta = (event_ts - prev_ts).total_seconds()
                if delta > 0:
                    await asyncio.sleep(delta / self.speed)
                prev_ts = event_ts

                with get_db_context() as db:
                    ev_in = EventIn(**event)
                    ingest_events([ev_in], db)
                    store_id = event["store_id"]
                    metrics = get_store_metrics(store_id, db)
                    funnel = get_store_funnel(store_id, db)
                    heatmap = get_store_heatmap(store_id, db)
                    anomalies = get_store_anomalies(store_id, db)
                    await broadcast_update({
                        "type": "event",
                        "store_id": store_id,
                        "data": ev_in.model_dump(),
                        "funnel": [s.model_dump() for s in funnel.stages],
                        "heatmap": [z.model_dump() for z in heatmap.zones],
                        "anomalies": [a.model_dump() for a in anomalies.anomalies],
                        "metrics": metrics.model_dump(),
                    })
            except asyncio.CancelledError:
                log.info("Simulation cancelled.")
                break
            except Exception as e:
                log.error(f"Simulation loop error: {e}")
                await asyncio.sleep(0.1)


sim_manager = SimulationManager()


# ─── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health", response_model=HealthResponse, tags=["health"])
def health_check(db: Session = Depends(get_db)):
    return get_health(db)


@app.post("/events/ingest", response_model=IngestResponse, tags=["ingestion"])
async def ingest(batch: IngestBatch, db: Session = Depends(get_db)):
    result = ingest_events(batch.events, db)
    # Broadcast metrics update for each affected store
    store_ids = {e.store_id for e in batch.events}
    for store_id in store_ids:
        try:
            metrics = get_store_metrics(store_id, db)
            funnel = get_store_funnel(store_id, db)
            heatmap = get_store_heatmap(store_id, db)
            anomalies = get_store_anomalies(store_id, db)

            latest_event = batch.events[-1]

            await broadcast_update({
                "type": "event",
                "store_id": store_id,
                "data": latest_event.model_dump(),
                "funnel": [s.model_dump() for s in funnel.stages],
                "heatmap": [z.model_dump() for z in heatmap.zones],
                "anomalies": [a.model_dump() for a in anomalies.anomalies],
                "metrics": metrics.model_dump(),
            })
        except Exception as e:
            log.warning(f"Failed to broadcast metrics for {store_id}: {e}")
    return result


@app.get("/stores/{store_id}/metrics", response_model=StoreMetrics, tags=["analytics"])
def store_metrics(store_id: str, db: Session = Depends(get_db)):
    return get_store_metrics(store_id, db)


@app.get("/stores/{store_id}/funnel", response_model=FunnelResponse, tags=["analytics"])
def store_funnel(store_id: str, db: Session = Depends(get_db)):
    return get_store_funnel(store_id, db)


@app.get("/stores/{store_id}/heatmap", response_model=HeatmapResponse, tags=["analytics"])
def store_heatmap(store_id: str, db: Session = Depends(get_db)):
    return get_store_heatmap(store_id, db)


@app.get("/stores/{store_id}/anomalies", response_model=AnomaliesResponse, tags=["analytics"])
def store_anomalies(store_id: str, db: Session = Depends(get_db)):
    return get_store_anomalies(store_id, db)


@app.get("/metrics", tags=["analytics"])
def all_stores_metrics(db: Session = Depends(get_db)):
    """Aggregate metrics across all known stores. Returns a list of StoreMetrics."""
    from sqlalchemy import distinct as sq_distinct
    store_ids = [sid for (sid,) in db.query(sq_distinct(Event.store_id)).all()]
    return {"stores": [get_store_metrics(sid, db).model_dump() for sid in store_ids]}


# ─── Simulation endpoints ──────────────────────────────────────────────────────

@app.post("/simulation/start", tags=["simulation"])
async def simulation_start(speed: float = 1.0, cam_id: str = "CAM_1"):
    sim_manager.start(speed)
    return {"status": "started", "speed": speed}


@app.post("/simulation/stop", tags=["simulation"])
async def simulation_stop():
    sim_manager.stop()
    return {"status": "stopped"}


@app.post("/simulation/speed", tags=["simulation"])
async def simulation_speed(speed: float):
    sim_manager.set_speed(speed)
    return {"status": "updated", "speed": speed}


# ─── Video streaming ───────────────────────────────────────────────────────────

@app.get("/video/{cam_id}", tags=["video"])
async def stream_video(cam_id: str, request: Request):
    video_path = _resolve_video_path(cam_id)
    if not video_path:
        raise HTTPException(status_code=404, detail=f"Camera {cam_id} not found or video unavailable.")

    file_size = video_path.stat().st_size
    range_header = request.headers.get("range")

    if range_header:
        start, end = range_header.replace("bytes=", "").split("-")
        start = int(start)
        end = int(end) if end else file_size - 1
        chunk_size = end - start + 1

        def iter_file():
            with open(video_path, "rb") as f:
                f.seek(start)
                remaining = chunk_size
                while remaining > 0:
                    data = f.read(min(65536, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return StreamingResponse(
            iter_file(),
            status_code=206,
            media_type="video/mp4",
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(chunk_size),
            },
        )

    def iter_whole():
        with open(video_path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(
        iter_whole(),
        media_type="video/mp4",
        headers={"Accept-Ranges": "bytes", "Content-Length": str(file_size)},
    )


if __name__ == "__main__":
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("app.main:app", host="0.0.0.0", port=port, reload=False)
