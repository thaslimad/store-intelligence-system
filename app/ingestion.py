"""
app/ingestion.py — Event ingest, validation, and deduplication.

Key design decisions:
  - Idempotent by event_id: duplicate events are silently skipped
  - Partial success: malformed events are rejected with structured errors
  - Batch limit: 500 events per request
  - Validation: full Pydantic validation before any DB write
"""

import logging
from typing import Dict, List
from sqlalchemy.orm import Session

from app.models import Event, EventIn, IngestResponse

log = logging.getLogger(__name__)


def ingest_events(events: List[EventIn], db: Session) -> IngestResponse:
    """Ingest a batch of events. Returns counts of accepted, rejected, and duplicate events."""
    accepted = 0
    rejected = 0
    duplicate = 0
    errors: List[Dict] = []

    for ev in events:
        existing = db.query(Event.id).filter(Event.event_id == ev.event_id).first()
        if existing:
            duplicate += 1
            continue

        try:
            with db.begin_nested():
                db_event = Event(
                    event_id=ev.event_id,
                    store_id=ev.store_id,
                    camera_id=ev.camera_id,
                    visitor_id=ev.visitor_id,
                    event_type=ev.event_type,
                    timestamp=ev.timestamp,
                    zone_id=ev.zone_id,
                    dwell_ms=ev.dwell_ms,
                    is_staff=ev.is_staff,
                    confidence=ev.confidence,
                    queue_depth=ev.metadata.queue_depth,
                    sku_zone=ev.metadata.sku_zone,
                    session_seq=ev.metadata.session_seq,
                )
                db.add(db_event)
            accepted += 1
        except Exception as e:
            rejected += 1
            errors.append({"event_id": ev.event_id, "error": str(e)})
            log.warning(f"Failed to insert event {ev.event_id}: {e}")
            continue

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        log.error(f"Batch commit failed: {e}")
        return IngestResponse(
            accepted=0,
            rejected=len(events),
            duplicate=0,
            errors=[{"error": f"Batch commit failed: {e}"}],
        )

    return IngestResponse(accepted=accepted, rejected=rejected, duplicate=duplicate, errors=errors)


def ingest_pos_transactions(csv_path: str, db: Session) -> int:
    """Load POS transactions from CSV into the database."""
    import csv
    from datetime import datetime, timezone
    from collections import defaultdict
    from app.models import POSTransaction

    count = 0
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []

        if "transaction_id" in fieldnames:
            for row in reader:
                existing = db.query(POSTransaction.id).filter(
                    POSTransaction.transaction_id == row["transaction_id"]
                ).first()
                if existing:
                    continue
                db.add(POSTransaction(
                    transaction_id=row["transaction_id"],
                    store_id=row["store_id"],
                    timestamp=row["timestamp"],
                    basket_value_inr=float(row.get("basket_value_inr") or 0.0),
                ))
                count += 1
        elif "order_id" in fieldnames:
            orders = defaultdict(lambda: {"total_amount": 0.0, "store_id": None, "timestamp": None})
            for row in reader:
                order_id = row.get("order_id")
                if not order_id:
                    continue
                orders[order_id]["total_amount"] += float(row.get("total_amount") or 0.0)
                if not orders[order_id]["timestamp"]:
                    orders[order_id]["store_id"] = row.get("store_id")
                    try:
                        date_dt = datetime.strptime(row["order_date"].strip(), "%d-%m-%Y")
                        date_part = date_dt.strftime("%Y-%m-%d")
                        time_part = row["order_time"].strip()
                        orders[order_id]["timestamp"] = f"{date_part}T{time_part}Z"
                    except Exception as e:
                        log.warning(f"Failed to parse date/time: {e}")
                        orders[order_id]["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            for order_id, info in orders.items():
                existing = db.query(POSTransaction.id).filter(
                    POSTransaction.transaction_id == order_id
                ).first()
                if existing:
                    continue
                db.add(POSTransaction(
                    transaction_id=order_id,
                    store_id=info["store_id"],
                    timestamp=info["timestamp"],
                    basket_value_inr=info["total_amount"],
                ))
                count += 1
        else:
            log.error(f"Unknown POS CSV schema headers: {fieldnames}")
            return 0

    db.commit()
    log.info(f"Loaded {count} POS transactions.")
    return count
