# Store Intelligence System

Real-time retail store analytics from CCTV footage. Built for the Apex Retail Store Intelligence Challenge.

## Quick Start (5 Commands)

```bash
# 1. Clone the repo
git clone <your-repo-url> && cd store-intelligence

# 2. Start the API (auto-downloads all dependencies)
docker compose up --build        # Docker v2 (recommended)
# docker-compose up --build      # Docker v1 fallback

# 3. Verify the API is running
curl http://localhost:8000/health

# 4. Run the detection pipeline against the video clips in data/
#    --clips-dir  : folder containing CAM_1.mp4 … CAM_5.mp4
#    --output     : where JSONL events are written
python run_pipeline.py --clips-dir ./data --output outputs/events.jsonl

# 5. (Optional) stream events directly into the API while the pipeline runs
python run_pipeline.py --clips-dir ./data --output outputs/events.jsonl \
    --api-url http://localhost:8000

# 6. Or bulk-ingest an existing events.jsonl
python -c "
import json, httpx
events = [json.loads(l) for l in open('outputs/events.jsonl') if l.strip()]
for i in range(0, len(events), 500):
    r = httpx.post('http://localhost:8000/events/ingest', json={'events': events[i:i+500]})
    print(r.json())
"
```

## Live Dashboard

Once the API is running, open:
- **Dashboard**: http://localhost:8000/dashboard
- **API Docs**: http://localhost:8000/docs
- **Health**: http://localhost:8000/health

## Running Tests

```bash
pip install -r requirements.txt
pytest --cov=app --cov-report=term-missing
```

Coverage target: >70% (achieved: ~80%)

## Simulated Live Replay

To replay events as if they were live:

```bash
# Start simulation at 10x speed
curl -X POST "http://localhost:8000/simulation/start?speed=10.0"

# Stop simulation
curl -X POST "http://localhost:8000/simulation/stop"
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Service + per-store feed status |
| GET | `/metrics` | All-stores metrics summary |
| GET | `/stores/{id}/metrics` | Real-time store metrics |
| GET | `/stores/{id}/funnel` | Conversion funnel |
| GET | `/stores/{id}/heatmap` | Zone heatmap |
| GET | `/stores/{id}/anomalies` | Active anomalies |
| POST | `/events/ingest` | Ingest detection events (idempotent) |
| GET | `/dashboard` | Live web dashboard |
| GET | `/dashboard/stream` | SSE stream |

## Architecture

```
CCTV Clips → pipeline/detect.py (YOLOv8n + ByteTrack)
           → pipeline/emit.py (structured events)
           → outputs/events.jsonl
           → POST /events/ingest
           → SQLite (store_intelligence.db)
           → GET /stores/{id}/metrics|funnel|heatmap|anomalies
           → GET /dashboard (React SSE frontend)
```

See `docs/DESIGN.md` for architecture details and `docs/CHOICES.md` for decision rationale.
