"""
app/dashboard.py — Live SSE dashboard with real-time store metrics.

Serves a full HTML dashboard at /dashboard that auto-updates as events
are ingested using Server-Sent Events (SSE).
"""

import json
import asyncio
import logging
from datetime import datetime, timezone
from typing import AsyncGenerator, List

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct, update

from app.database import get_db
from app.metrics import get_store_metrics
from app.models import Event

log = logging.getLogger(__name__)
router = APIRouter()

_sse_subscribers: List[asyncio.Queue] = []


async def broadcast_update(data: dict):
    """Push a metric update to all connected SSE clients."""
    for queue in _sse_subscribers:
        try:
            queue.put_nowait(data)
        except asyncio.QueueFull:
            pass


@router.get("/dashboard", response_class=HTMLResponse, tags=["dashboard"])
async def dashboard_page():
    """Serve the live dashboard HTML page."""
    return HTMLResponse(content=DASHBOARD_HTML)


@router.get("/dashboard/stream", tags=["dashboard"])
async def dashboard_stream(request: Request, db: Session = Depends(get_db)):
    """SSE endpoint — streams live metric updates to the dashboard."""
    queue: asyncio.Queue = asyncio.Queue(maxsize=50)
    _sse_subscribers.append(queue)

    async def event_generator() -> AsyncGenerator[str, None]:
        try:
            stores = [sid for (sid,) in db.query(distinct(Event.store_id)).all()]
            for store_id in stores:
                try:
                    metrics = get_store_metrics(store_id, db)
                    payload = {"type": "metrics", "store_id": store_id, "data": metrics.model_dump()}
                    yield f"data: {json.dumps(payload)}\n\n"
                except Exception as e:
                    log.warning(f"Failed to get initial metrics for {store_id}: {e}")

            while True:
                if await request.is_disconnected():
                    break
                try:
                    update = await asyncio.wait_for(queue.get(), timeout=4.0)
                    yield f"data: {json.dumps(update)}\n\n"
                except asyncio.TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            if queue in _sse_subscribers:
                _sse_subscribers.remove(queue)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Store Intelligence — Command Center</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap');
  :root {
    --bg: #0a0a0f; --surface: #13131a; --surface2: #1a1a26;
    --border: #2a2a3d; --accent: #7c3aed; --accent2: #06b6d4;
    --success: #10b981; --warning: #f59e0b; --danger: #ef4444;
    --text: #e2e8f0; --text2: #94a3b8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: 'Inter', sans-serif; background: var(--bg); color: var(--text); min-height: 100vh; }
  .header {
    background: linear-gradient(135deg, var(--surface) 0%, #16162a 100%);
    border-bottom: 1px solid var(--border);
    padding: 20px 32px;
    display: flex; align-items: center; justify-content: space-between;
  }
  .header h1 {
    font-size: 1.5rem; font-weight: 700;
    background: linear-gradient(90deg, #7c3aed, #06b6d4);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent; background-clip: text;
  }
  .status-badge { display: flex; align-items: center; gap: 8px; font-size: 0.85rem; color: var(--text2); }
  .status-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--success); animation: pulse 2s infinite; }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
  .container { padding: 32px; max-width: 1600px; margin: 0 auto; }
  .stores-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(600px, 1fr)); gap: 24px; }
  .store-card {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 16px; overflow: hidden; transition: border-color 0.3s;
  }
  .store-card.updated { border-color: var(--accent); animation: flash 0.5s ease; }
  @keyframes flash { 0%{box-shadow:0 0 0 0 rgba(124,58,237,0.4)} 100%{box-shadow:0 0 0 12px rgba(124,58,237,0)} }
  .store-header {
    background: linear-gradient(135deg, var(--surface2), #1d1d2e);
    padding: 20px 24px; border-bottom: 1px solid var(--border);
    display: flex; justify-content: space-between; align-items: center;
  }
  .store-name { font-size: 1rem; font-weight: 600; }
  .store-id { font-size: 0.75rem; color: var(--text2); margin-top: 2px; }
  .last-update { font-size: 0.75rem; color: var(--text2); }
  .metrics-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1px; background: var(--border); }
  .metric { background: var(--surface); padding: 20px; text-align: center; }
  .metric-value { font-size: 2rem; font-weight: 700; color: var(--accent2); }
  .metric-label { font-size: 0.75rem; color: var(--text2); margin-top: 4px; text-transform: uppercase; letter-spacing: 0.05em; }
  .zone-section { padding: 20px 24px; border-top: 1px solid var(--border); }
  .zone-section h3 { font-size: 0.85rem; font-weight: 600; color: var(--text2); margin-bottom: 14px; text-transform: uppercase; letter-spacing: 0.05em; }
  .zone-bar { margin-bottom: 10px; }
  .zone-bar-label { display: flex; justify-content: space-between; font-size: 0.8rem; margin-bottom: 4px; }
  .zone-bar-track { height: 6px; background: var(--border); border-radius: 3px; overflow: hidden; }
  .zone-bar-fill { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2)); border-radius: 3px; transition: width 0.6s ease; }
  .empty-state { padding: 48px; text-align: center; color: var(--text2); font-size: 0.9rem; }
  .spinner { width: 32px; height: 32px; border: 3px solid var(--border); border-top-color: var(--accent); border-radius: 50%; animation: spin 0.8s linear infinite; margin: 0 auto 12px; }
  @keyframes spin { to { transform: rotate(360deg); } }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 9999px; font-size: 0.7rem; font-weight: 600; }
  .badge-success { background: rgba(16,185,129,0.15); color: var(--success); }
  .badge-warn { background: rgba(245,158,11,0.15); color: var(--warning); }
  .badge-danger { background: rgba(239,68,68,0.15); color: var(--danger); }
</style>
</head>
<body>
<div class="header">
  <div>
    <h1>Store Intelligence Command Center</h1>
    <div style="font-size:0.8rem;color:var(--text2);margin-top:4px">Real-time CCTV analytics pipeline</div>
  </div>
  <div class="status-badge">
    <div class="status-dot" id="conn-dot"></div>
    <span id="conn-label">Connecting...</span>
  </div>
</div>
<div class="container">
  <div id="stores-grid" class="stores-grid">
    <div class="store-card">
      <div class="empty-state">
        <div class="spinner"></div>
        <div>Connecting to live feed...</div>
      </div>
    </div>
  </div>
</div>
<script>
const stores = {};
let connected = false;

function fmt(n, decimals=1) { return (n||0).toFixed(decimals); }
function pct(n) { return fmt((n||0)*100)+'%'; }

function renderStore(sid, data) {
  const existing = document.getElementById('store-'+sid);
  const zones = data.avg_dwell_per_zone || [];
  const maxDwell = Math.max(...zones.map(z=>z.avg_dwell_seconds), 1);

  const zoneBars = zones.slice(0,6).map(z => `
    <div class="zone-bar">
      <div class="zone-bar-label">
        <span>${z.zone_id}</span>
        <span>${fmt(z.avg_dwell_seconds)}s · ${z.visit_count} visits</span>
      </div>
      <div class="zone-bar-track">
        <div class="zone-bar-fill" style="width:${Math.round(z.avg_dwell_seconds/maxDwell*100)}%"></div>
      </div>
    </div>`).join('');

  const convClass = data.conversion_rate > 0.3 ? 'badge-success' : data.conversion_rate > 0.15 ? 'badge-warn' : 'badge-danger';
  const html = `
    <div class="store-header">
      <div>
        <div class="store-name">${sid.replace(/_/g,' ')}</div>
        <div class="store-id">${sid}</div>
      </div>
      <div style="text-align:right">
        <span class="badge ${convClass}">${pct(data.conversion_rate)} conv.</span>
        <div class="last-update" id="ts-${sid}">Updated just now</div>
      </div>
    </div>
    <div class="metrics-grid">
      <div class="metric"><div class="metric-value">${data.unique_visitors||0}</div><div class="metric-label">Visitors</div></div>
      <div class="metric"><div class="metric-value">${data.queue_depth||0}</div><div class="metric-label">Queue Depth</div></div>
      <div class="metric"><div class="metric-value">${pct(data.abandonment_rate)}</div><div class="metric-label">Abandonment</div></div>
    </div>
    ${zones.length ? `<div class="zone-section"><h3>Zone Dwell Times</h3>${zoneBars}</div>` : ''}
  `;

  if (existing) {
    existing.innerHTML = html;
    existing.classList.remove('updated');
    void existing.offsetWidth;
    existing.classList.add('updated');
  } else {
    const card = document.createElement('div');
    card.className = 'store-card updated';
    card.id = 'store-'+sid;
    card.innerHTML = html;
    const grid = document.getElementById('stores-grid');
    if (grid.querySelector('.empty-state')) grid.innerHTML = '';
    grid.appendChild(card);
  }
}

function connect() {
  const es = new EventSource('/dashboard/stream');
  es.onopen = () => {
    connected = true;
    document.getElementById('conn-dot').style.background = 'var(--success)';
    document.getElementById('conn-label').textContent = 'Live';
  };
  es.onmessage = (e) => {
    try {
      const msg = JSON.parse(e.data);
      if (msg.type === 'metrics') {
        stores[msg.store_id] = msg.data;
        renderStore(msg.store_id, msg.data);
      } else if (msg.type === 'reset') {
        document.getElementById('stores-grid').innerHTML = '<div class="store-card"><div class="empty-state"><div class="spinner"></div><div>Simulation reset — waiting for events...</div></div></div>';
      }
    } catch(err) {}
  };
  es.onerror = () => {
    connected = false;
    document.getElementById('conn-dot').style.background = 'var(--danger)';
    document.getElementById('conn-label').textContent = 'Reconnecting...';
    es.close();
    setTimeout(connect, 3000);
  };
}
connect();
</script>
</body>
</html>"""
