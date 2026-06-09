"""
app/health.py — Service health check.
"""

import logging
from datetime import datetime, timezone
from typing import List
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct

from app.models import Event, HealthResponse, StoreHealth
from app.database import check_db_health

log = logging.getLogger(__name__)

STALE_FEED_THRESHOLD_SECONDS = 600  # 10 minutes


def get_health(db: Session) -> HealthResponse:
    """Return service health and per-store feed lag status."""
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    db_ok = check_db_health()
    database_status = "OK" if db_ok else "ERROR"

    stores: List[StoreHealth] = []
    store_ids = [sid for (sid,) in db.query(distinct(Event.store_id)).all()]

    for store_id in store_ids:
        latest = (
            db.query(Event.timestamp)
            .filter(Event.store_id == store_id)
            .order_by(Event.timestamp.desc())
            .first()
        )

        if not latest:
            stores.append(StoreHealth(
                store_id=store_id,
                last_event_timestamp=None,
                lag_seconds=None,
                status="NO_DATA",
            ))
            continue

        try:
            last_ts = datetime.fromisoformat(latest.timestamp.replace("Z", "+00:00"))
            lag_seconds = (now - last_ts).total_seconds()
            status = "STALE_FEED" if lag_seconds > STALE_FEED_THRESHOLD_SECONDS else "HEALTHY"
        except ValueError:
            lag_seconds = None
            status = "NO_DATA"

        stores.append(StoreHealth(
            store_id=store_id,
            last_event_timestamp=latest.timestamp,
            lag_seconds=round(lag_seconds, 1) if lag_seconds is not None else None,
            status=status,
        ))

    if not db_ok:
        service_status = "DOWN"
    elif any(s.status == "STALE_FEED" for s in stores):
        service_status = "DEGRADED"
    else:
        service_status = "UP"

    return HealthResponse(
        service_status=service_status,
        database_status=database_status,
        stores=stores,
        checked_at=now_str,
    )
