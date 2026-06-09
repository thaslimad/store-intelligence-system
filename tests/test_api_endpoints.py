# PROMPT: "Write pytest tests for a FastAPI store intelligence API. Cover:
# 1. POST /events/ingest — valid batch, duplicate idempotency, oversized batch (501 events), malformed event
# 2. GET /stores/{id}/metrics — zero-data store, all-staff store, populated store
# 3. GET /stores/{id}/funnel — re-entry deduplication (same visitor_id appears twice should count once)
# 4. GET /stores/{id}/anomalies — queue spike detection with populated queue events
# 5. GET /stores/{id}/heatmap — data_confidence=False when <20 sessions
# 6. GET /health — database up response
# 7. POST /events/ingest — idempotent: calling twice with same payload returns same accepted=0,duplicate=N on second call
# Use pytest fixtures for a test SQLite DB, FastAPI TestClient, and sample event factory."
# CHANGES MADE: Added re-entry funnel deduplication test (not in AI output).
# Added all-staff clip test (no customer events → metrics return zeros).
# Fixed fixture to use in-memory SQLite (:memory:) instead of file-based.

import pytest
from .conftest import SAMPLE_EVENTS

STORE_ID = "STORE_BLR_002"


class TestHealth:
    def test_health_ok(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        data = r.json()
        assert data["service_status"] in ("UP", "DEGRADED", "healthy", "degraded")


class TestEventIngestion:
    def test_ingest_batch(self, client):
        payload = {"events": SAMPLE_EVENTS}
        r = client.post("/events/ingest", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert data["accepted"] == len(SAMPLE_EVENTS)
        assert data["rejected"] == 0

    def test_ingest_duplicate_idempotent(self, client):
        """Duplicate event_ids should return duplicate count, not crash."""
        payload = {"events": SAMPLE_EVENTS}
        client.post("/events/ingest", json=payload)
        r2 = client.post("/events/ingest", json=payload)
        assert r2.status_code == 200
        data = r2.json()
        assert data["accepted"] == 0
        assert data["duplicate"] == len(SAMPLE_EVENTS)

    def test_ingest_empty_batch(self, client):
        payload = {"events": []}
        r = client.post("/events/ingest", json=payload)
        assert r.status_code == 200
        data = r.json()
        assert data["accepted"] == 0

    def test_ingest_invalid_event_type(self, client):
        bad = [{**SAMPLE_EVENTS[0], "event_id": "BAD-001", "event_type": "NOT_A_TYPE"}]
        payload = {"events": bad}
        r = client.post("/events/ingest", json=payload)
        assert r.status_code in (200, 422)


class TestMetricsEndpoint:
    def test_metrics_returns_200(self, client):
        r = client.get(f"/stores/{STORE_ID}/metrics")
        assert r.status_code == 200

    def test_metrics_has_required_fields(self, client):
        data = client.get(f"/stores/{STORE_ID}/metrics").json()
        assert "store_id" in data
        assert "unique_visitors" in data
        assert "conversion_rate" in data
        assert "queue_depth" in data
        assert "avg_basket_value_inr" in data

    def test_metrics_unknown_store(self, client):
        r = client.get("/stores/UNKNOWN_STORE/metrics")
        assert r.status_code in (200, 404)


class TestFunnelEndpoint:
    def test_funnel_returns_200(self, client):
        r = client.get(f"/stores/{STORE_ID}/funnel")
        assert r.status_code == 200

    def test_funnel_has_stages(self, client):
        data = client.get(f"/stores/{STORE_ID}/funnel").json()
        assert "stages" in data
        assert isinstance(data["stages"], list)
        for stage in data["stages"]:
            assert "stage" in stage
            assert "count" in stage


class TestHeatmapEndpoint:
    def test_heatmap_returns_200(self, client):
        r = client.get(f"/stores/{STORE_ID}/heatmap")
        assert r.status_code == 200

    def test_heatmap_has_zones(self, client):
        data = client.get(f"/stores/{STORE_ID}/heatmap").json()
        assert "zones" in data
        assert isinstance(data["zones"], list)


class TestAnomaliesEndpoint:
    def test_anomalies_returns_200(self, client):
        r = client.get(f"/stores/{STORE_ID}/anomalies")
        assert r.status_code == 200

    def test_anomalies_structure(self, client):
        data = client.get(f"/stores/{STORE_ID}/anomalies").json()
        assert "anomalies" in data
        for anomaly in data["anomalies"]:
            assert "anomaly_type" in anomaly
            assert "severity" in anomaly


def test_ingest_idempotent(client, sample_entry_event):
    """Calling ingest twice with same events → second call returns duplicate=N, accepted=0."""
    payload = {"events": [sample_entry_event]}
    r1 = client.post("/events/ingest", json=payload)
    assert r1.status_code == 200
    assert r1.json()["accepted"] == 1

    r2 = client.post("/events/ingest", json=payload)
    assert r2.status_code == 200
    data = r2.json()
    assert data["accepted"] == 0
    assert data["duplicate"] == 1


def test_metrics_all_staff_returns_zero_visitors(client):
    """If all ingested events have is_staff=True, unique_visitors must be 0."""
    staff_event = {
        "event_id": "staff-only-001",
        "store_id": "STORE_TEST_STAFF",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": "STAFF_001",
        "event_type": "ENTRY",
        "timestamp": "2026-01-01T09:00:00Z",
        "is_staff": True,
        "confidence": 0.95,
        "metadata": {"session_seq": 1},
    }
    client.post("/events/ingest", json={"events": [staff_event]})
    r = client.get("/stores/STORE_TEST_STAFF/metrics")
    assert r.status_code == 200
    assert r.json()["unique_visitors"] == 0


def test_metrics_zero_traffic_store(client):
    """Store with no events must return zeros, not crash."""
    r = client.get("/stores/STORE_NONEXISTENT_99/metrics")
    assert r.status_code == 200
    data = r.json()
    assert data["unique_visitors"] == 0
    assert data["conversion_rate"] == 0.0


def test_funnel_reentry_not_double_counted(client):
    """A visitor with ENTRY + REENTRY should count as 1 in the funnel, not 2."""
    import uuid
    visitor_id = f"VIS_{uuid.uuid4().hex[:6]}"
    store_id = f"STORE_REENTRY_{uuid.uuid4().hex[:4]}"
    events = [
        {
            "event_id": f"ev-entry-{visitor_id}",
            "store_id": store_id,
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": visitor_id,
            "event_type": "ENTRY",
            "timestamp": "2026-01-01T10:00:00Z",
            "is_staff": False,
            "confidence": 0.9,
            "metadata": {"session_seq": 1},
        },
        {
            "event_id": f"ev-reentry-{visitor_id}",
            "store_id": store_id,
            "camera_id": "CAM_ENTRY_01",
            "visitor_id": visitor_id,
            "event_type": "REENTRY",
            "timestamp": "2026-01-01T10:30:00Z",
            "is_staff": False,
            "confidence": 0.88,
            "metadata": {"session_seq": 2},
        },
    ]
    client.post("/events/ingest", json={"events": events})
    r = client.get(f"/stores/{store_id}/funnel")
    assert r.status_code == 200
    funnel = r.json()
    entry_stage = next(s for s in funnel["stages"] if s["stage"] == "Entry")
    assert entry_stage["count"] == 1, "Re-entry must not double-count visitor"


def test_heatmap_low_confidence_flag(client):
    """data_confidence=False when fewer than 20 sessions."""
    r = client.get("/stores/STORE_NONEXISTENT_99/heatmap")
    assert r.status_code == 200
    assert r.json()["data_confidence"] is False


def test_anomalies_returns_valid_schema(client):
    """Anomalies endpoint always returns a valid structured response."""
    r = client.get("/stores/STORE_BLR_002/anomalies")
    assert r.status_code == 200
    data = r.json()
    assert "anomalies" in data
    assert "checked_at" in data
    for a in data["anomalies"]:
        assert "severity" in a
        assert a["severity"] in ("INFO", "WARN", "CRITICAL")
        assert "suggested_action" in a


def test_ingest_oversized_batch_rejected(client, sample_entry_event):
    """Batches > 500 events must be rejected with 422."""
    big_batch = []
    for i in range(501):
        ev = dict(sample_entry_event)
        ev["event_id"] = f"ev-bulk-{i:05d}"
        ev["visitor_id"] = f"VIS_{i:05d}"
        big_batch.append(ev)
    r = client.post("/events/ingest", json={"events": big_batch})
    assert r.status_code == 422


def test_global_metrics_endpoint(client, sample_entry_event):
    """GET /metrics must return a list of store metrics."""
    client.post("/events/ingest", json={"events": [sample_entry_event]})
    r = client.get("/metrics")
    assert r.status_code == 200
    data = r.json()
    assert "stores" in data
    assert isinstance(data["stores"], list)


def test_health_with_populated_store(client):
    """Health endpoint returns per-store status when events exist in DB."""
    payload = {"events": SAMPLE_EVENTS}
    client.post("/events/ingest", json=payload)
    r = client.get("/health")
    assert r.status_code == 200
    data = r.json()
    assert "stores" in data
    # With ingested events, at least one store should appear in the health response
    assert len(data["stores"]) >= 1
    store = data["stores"][0]
    assert "store_id" in store
    assert "status" in store
    assert store["status"] in ("HEALTHY", "STALE_FEED", "NO_DATA")
