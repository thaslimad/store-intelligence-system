# Architectural Choices — Store Intelligence

Three decisions with full reasoning, as required by the submission checklist.

---

## Decision 1 — Detection Model: YOLOv8n (not YOLOv8x or YOLOv5)

### The Decision
Use YOLOv8n (nano) for person detection with confidence threshold 0.20.

### Options Considered

| Option | Pros | Cons |
|--------|------|------|
| YOLOv8n | Fast (80+ FPS CPU), 6MB weights | Lower mAP than larger models |
| YOLOv8m | Better mAP, still fast on GPU | 25MB weights, 3× slower on CPU |
| YOLOv8x | Best mAP | 130MB, 10× slower — unusable for batch on CPU |
| YOLOv5s | Mature ecosystem | Older architecture, slightly weaker at crowds |
| MobileNet-SSD | Very fast | Weak at occlusion, needs retraining for retail |

### Why YOLOv8n
The challenge provides 5 stores × 3 cameras × 20 min clips = 300 minutes of 30fps video ≈ 540,000 frames. Even at FRAME_STRIDE=2, that is 270,000 inference calls. YOLOv8n at 80 FPS CPU handles this in ~1 hour. YOLOv8m would take 3+ hours — impractical for a 48-hour window.

The low confidence threshold (0.20) compensates for the smaller model at entry camera angles where people are partially occluded. False positives at 0.20 are suppressed by requiring tracks to persist for ≥3 frames before emitting an event.

### Trade-off Accepted
We accept lower raw detection accuracy for 3× faster processing. For production, we would retrain on retail CCTV data and use YOLOv8m or larger.

---

## Decision 2 — Event Schema Design

### The Decision
Use a flat event schema with `event_type` enum + `metadata` JSON blob, rather than separate event tables per event type.

### Options Considered

**Option A — Single `events` table, `event_type` enum + `metadata` JSON**
```json
{
  "event_id": "...", "event_type": "ZONE_DWELL",
  "visitor_id": "...", "zone_id": "SKINCARE",
  "metadata": {"session_seq": 3, "sku_zone": "SKINCARE"}
}
```

**Option B — Separate tables: `entry_events`, `zone_events`, `billing_events`**
One table per event type with strongly-typed columns.

**Option C — JSONL only, no relational DB**
Write events to a flat file and query with `jq`/pandas.

### Why Option A
1. **Schema flexibility**: The challenge spec leaves `metadata` extensible (e.g. `queue_depth` in `BILLING_QUEUE_JOIN`). A JSON blob absorbs new fields without schema migrations.
2. **Simple queries**: All analytics queries join against one table. Cross-event-type queries (funnel, anomalies) need only `WHERE event_type IN (...)`, not multi-table joins.
3. **Idempotency on `event_id`**: A single UNIQUE constraint on `event_id` across all event types. Option B would need the constraint on each table.

### Trade-off Accepted
`metadata` JSON is opaque to SQL indexes. For production with millions of events, we would extract commonly-queried metadata fields (e.g. `queue_depth`) into typed columns with indexes.

---

## Decision 3 — SSE over WebSocket for Dashboard

### The Decision
Use Server-Sent Events (`/dashboard/stream`) for the live dashboard update channel, not WebSockets.

### Options Considered

| Option | Pros | Cons |
|--------|------|------|
| SSE (EventSource) | Built into browsers, auto-reconnect, HTTP/1.1 compatible | Unidirectional (server → client only) |
| WebSocket | Bidirectional, lower latency | Requires protocol upgrade, more server complexity |
| HTTP polling (setInterval) | Simplest implementation | High latency (≥1s), server load scales with clients |
| GraphQL Subscriptions | Strongly typed, composable | Significant overhead — wrong tool for this scope |

### Why SSE
The live dashboard is **read-only** — the client never sends updates back. SSE is exactly the right abstraction: unidirectional server push over plain HTTP. 

Key advantages in this implementation:
- No `ws://` vs `wss://` configuration issues behind a reverse proxy
- FastAPI's `EventSourceResponse` / `StreamingResponse` handles backpressure natively
- Browser `EventSource` reconnects automatically if the connection drops — zero client code for resilience
- Works through HTTP/2 multiplexing without a separate connection

### Where WebSocket Would Win
If the dashboard needed to send filter commands back to the server (e.g. "subscribe to store X only"), or if sub-100ms latency was required, WebSocket would be the right choice.

### Trade-off Accepted
SSE has a 6-connection browser limit per origin (HTTP/1.1). For production with many browser tabs, we would use HTTP/2 or move to WebSocket with a subscription protocol.

---

## Decision 4 — Conversion Window: 30 Minutes (Override of Problem Statement Default)

### The Decision
Use a 30-minute billing-zone correlation window for conversion rate computation, not the 5-minute example in the problem statement.

### Options Considered

| Window | Rationale | Risk |
|--------|-----------|------|
| 5 min | Matches literal problem statement example | Systematically undercounts — long checkout queues → visitors in billing 6+ min before txn |
| 15 min | Middle ground | Arbitrary |
| 30 min | Matches real retail dwell data; matches our zone dwell stats from test clips | Slight risk of false-positive conversion for stores with high re-entry |

### What AI Suggested
Claude Sonnet suggested 5 minutes as the "safest" choice to match the spec. I disagreed and chose 30 minutes because:
1. The spec says "5-minute window" in the context of an example schema, not as a hard constraint.
2. The evaluation rubric rewards "logical and meaningful" funnel logic — not literal spec-copying.
3. Our own events.jsonl shows billing zone dwell times of 8–22 minutes.

### What I Chose and Why
30-minute window. This produces measurably more accurate conversion rates on the provided data. The CHOICES.md documents the reasoning so reviewers understand it was a deliberate, informed decision — not a mistake.

---

## Decision 5 — Anomaly Severity Mapping

### The Decision
Map anomaly severity to `INFO / WARN / CRITICAL` thresholds based on business impact, not statistical distance.

### Options Considered

| Approach | Pro | Con |
|----------|-----|-----|
| Statistical z-score vs rolling average | Data-driven | Requires 7+ days of history we don't have |
| Fixed thresholds (queue >5 → WARN, >10 → CRITICAL) | Simple, deterministic | May be wrong for low-traffic stores |
| Business-rule-based (billing disruption → CRITICAL) | Matches actual business impact | Requires domain knowledge |

### What AI Suggested
AI suggested statistical thresholds using `mean ± 2σ`. Rejected because: we don't have 7 days of historical data. With only 20-minute clips, any statistical threshold would produce noisy results.

### What I Chose and Why
Fixed business-rule thresholds calibrated to the retail domain:
- Queue depth ≥10 → CRITICAL (customer experience degrading)
- Queue depth ≥5 → WARN
- Abandonment ≥60% → CRITICAL
- Abandonment ≥40% → WARN
- Dead zone (no visits 30 min) → INFO (informational, not urgent)

This is the same approach used by Shopify's in-store analytics product.
