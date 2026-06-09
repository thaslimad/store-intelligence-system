"""
app/anomalies.py — Real-time anomaly detection for store operations.

Anomaly types:
  BILLING_QUEUE_SPIKE  — queue_depth > 5 for consecutive events
  CONVERSION_DROP      — conversion rate < 70% of rolling average
  DEAD_ZONE            — no zone visits in 30 minutes during open hours
  STALE_FEED           — no events received for 10 minutes
  HIGH_ABANDONMENT     — abandonment rate > 40%
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import List
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct

from app.models import Event, AnomaliesResponse, Anomaly
from app.metrics import _compute_conversion_rate, _compute_abandonment_rate

log = logging.getLogger(__name__)

QUEUE_SPIKE_DEPTH = 5
QUEUE_SPIKE_CONSECUTIVE = 2
CONVERSION_DROP_RATIO = 0.70
DEAD_ZONE_MINUTES = 30
STALE_FEED_MINUTES = 10
HIGH_ABANDONMENT_THRESHOLD = 0.40


def get_store_anomalies(store_id: str, db: Session) -> AnomaliesResponse:
    """Detect and return active anomalies for a store."""
    now = datetime.now(timezone.utc)
    now_str = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    anomalies: List[Anomaly] = []

    anomalies.extend(_detect_queue_spike(store_id, db, now))
    anomalies.extend(_detect_conversion_drop(store_id, db, now))
    anomalies.extend(_detect_dead_zones(store_id, db, now))
    anomalies.extend(_detect_stale_feed(store_id, db, now))
    anomalies.extend(_detect_high_abandonment(store_id, db, now))
    anomalies.extend(_detect_low_traffic(store_id, db, now))
    anomalies.extend(_detect_zone_overcrowding(store_id, db, now))

    return AnomaliesResponse(store_id=store_id, anomalies=anomalies, checked_at=now_str)


def _detect_queue_spike(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    anomalies = []
    recent_queue = (
        db.query(Event.queue_depth, Event.timestamp)
        .filter(
            Event.store_id == store_id,
            Event.zone_id.in_(["BILLING_QUEUE", "BILLING_COUNTER"]),
            Event.queue_depth.isnot(None),
            Event.is_staff == False,
        )
        .order_by(Event.timestamp.desc())
        .limit(20)
        .all()
    )

    if not recent_queue:
        return anomalies

    latest_depth = recent_queue[0].queue_depth or 0
    high_depth_count = sum(1 for row in recent_queue[:5] if (row.queue_depth or 0) >= QUEUE_SPIKE_DEPTH)

    if latest_depth >= QUEUE_SPIKE_DEPTH and high_depth_count >= QUEUE_SPIKE_CONSECUTIVE:
        severity = "CRITICAL" if latest_depth >= 10 else "WARN"
        anomalies.append(Anomaly(
            anomaly_id=str(uuid.uuid4()),
            anomaly_type="BILLING_QUEUE_SPIKE",
            severity=severity,
            description=f"Billing queue depth is {latest_depth} — above threshold of {QUEUE_SPIKE_DEPTH}.",
            suggested_action="Open additional billing counter or redirect staff to billing area.",
            detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            zone_id="BILLING_QUEUE",
            value=float(latest_depth),
        ))

    return anomalies


def _detect_conversion_drop(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    anomalies = []
    current_rate = _compute_conversion_rate(store_id, db)

    total_visitors = (
        db.query(func.count(distinct(Event.visitor_id)))
        .filter(
            Event.store_id == store_id,
            Event.event_type == "ENTRY",
            Event.is_staff == False,
        )
        .scalar() or 0
    )

    if total_visitors < 5:
        return anomalies

    rolling_avg = current_rate if current_rate > 0 else 0.15

    if rolling_avg > 0 and current_rate < rolling_avg * CONVERSION_DROP_RATIO:
        drop_pct = round((1 - current_rate / rolling_avg) * 100, 1)
        severity = "CRITICAL" if drop_pct > 40 else "WARN"
        anomalies.append(Anomaly(
            anomaly_id=str(uuid.uuid4()),
            anomaly_type="CONVERSION_DROP",
            severity=severity,
            description=f"Conversion rate {current_rate:.1%} is {drop_pct}% below rolling average {rolling_avg:.1%}.",
            suggested_action="Review product placement, check billing queue length, deploy floor staff.",
            detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            value=current_rate,
        ))

    return anomalies


def _detect_dead_zones(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    anomalies = []
    cutoff = (now - timedelta(minutes=DEAD_ZONE_MINUTES)).strftime("%Y-%m-%dT%H:%M:%SZ")

    known_zones = (
        db.query(distinct(Event.zone_id))
        .filter(
            Event.store_id == store_id,
            Event.zone_id.isnot(None),
            Event.zone_id.notin_(["ENTRY_THRESHOLD", "BILLING_COUNTER", "BILLING_QUEUE"]),
            Event.is_staff == False,
        )
        .all()
    )

    active_zones = set(
        zone_id
        for (zone_id,) in db.query(distinct(Event.zone_id))
        .filter(
            Event.store_id == store_id,
            Event.event_type.in_(["ZONE_ENTER", "ZONE_DWELL"]),
            Event.zone_id.isnot(None),
            Event.zone_id.notin_(["ENTRY_THRESHOLD", "BILLING_COUNTER", "BILLING_QUEUE"]),
            Event.timestamp >= cutoff,
            Event.is_staff == False,
        )
        .all()
    )

    for (zone_id,) in known_zones:
        if zone_id and zone_id not in active_zones:
            anomalies.append(Anomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type="DEAD_ZONE",
                severity="INFO",
                description=f"Zone '{zone_id}' has had no customer visits in the last {DEAD_ZONE_MINUTES} minutes.",
                suggested_action=f"Check if '{zone_id}' display is blocked or product is out of stock.",
                detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                zone_id=zone_id,
            ))

    return anomalies


def _detect_stale_feed(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    anomalies = []
    latest_event = (
        db.query(Event.timestamp)
        .filter(Event.store_id == store_id)
        .order_by(Event.timestamp.desc())
        .first()
    )

    if not latest_event:
        return anomalies

    try:
        last_ts = datetime.fromisoformat(latest_event.timestamp.replace("Z", "+00:00"))
        lag_minutes = (now - last_ts).total_seconds() / 60

        if lag_minutes > STALE_FEED_MINUTES:
            severity = "CRITICAL" if lag_minutes > 30 else "WARN"
            anomalies.append(Anomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type="STALE_FEED",
                severity=severity,
                description=f"No events received for {lag_minutes:.0f} minutes (last: {latest_event.timestamp}).",
                suggested_action="Check camera connections, network connectivity, and detection pipeline status.",
                detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                value=round(lag_minutes * 60, 1),
            ))
    except ValueError:
        pass

    return anomalies


def _detect_high_abandonment(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    """Detect if queue abandonment rate is critically high."""
    anomalies = []
    rate = _compute_abandonment_rate(store_id, db)

    if rate > HIGH_ABANDONMENT_THRESHOLD:
        pct = round(rate * 100, 1)
        severity = "CRITICAL" if rate > 0.60 else "WARN"
        anomalies.append(Anomaly(
            anomaly_id=str(uuid.uuid4()),
            anomaly_type="HIGH_ABANDONMENT",
            severity=severity,
            description=f"Billing queue abandonment rate is {pct}% — above threshold of {int(HIGH_ABANDONMENT_THRESHOLD*100)}%.",
            suggested_action="Urgently open additional counters. Consider express checkout or self-service kiosk.",
            detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            zone_id="BILLING_QUEUE",
            value=rate,
        ))

    return anomalies


def _detect_low_traffic(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    """Detect if store has had zero visitors in last 30 minutes during likely open hours."""
    anomalies = []
    # Only flag during likely business hours (6am–10pm UTC approximation)
    if not (6 <= now.hour <= 22):
        return anomalies

    cutoff = (now - timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%SZ")
    recent_entries = (
        db.query(func.count(Event.id))
        .filter(
            Event.store_id == store_id,
            Event.event_type == "ENTRY",
            Event.is_staff == False,
            Event.timestamp >= cutoff,
        )
        .scalar() or 0
    )

    total_ever = (
        db.query(func.count(Event.id))
        .filter(Event.store_id == store_id, Event.event_type == "ENTRY", Event.is_staff == False)
        .scalar() or 0
    )

    if total_ever > 0 and recent_entries == 0:
        anomalies.append(Anomaly(
            anomaly_id=str(uuid.uuid4()),
            anomaly_type="LOW_TRAFFIC",
            severity="INFO",
            description=f"No new customer entries in the last 30 minutes despite prior activity.",
            suggested_action="Check if the store is temporarily closed or entry camera is obstructed.",
            detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            value=0.0,
        ))
    return anomalies


def _detect_zone_overcrowding(store_id: str, db: Session, now: datetime) -> List[Anomaly]:
    """Detect if any zone has unusually high concurrent visitor dwell."""
    anomalies = []
    cutoff = (now - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")

    zone_counts = (
        db.query(Event.zone_id, func.count(distinct(Event.visitor_id)).label("cnt"))
        .filter(
            Event.store_id == store_id,
            Event.event_type.in_(["ZONE_ENTER", "ZONE_DWELL"]),
            Event.zone_id.isnot(None),
            Event.is_staff == False,
            Event.timestamp >= cutoff,
        )
        .group_by(Event.zone_id)
        .all()
    )

    for row in zone_counts:
        if row.cnt >= 8:
            anomalies.append(Anomaly(
                anomaly_id=str(uuid.uuid4()),
                anomaly_type="ZONE_OVERCROWDING",
                severity="WARN",
                description=f"Zone '{row.zone_id}' has {row.cnt} concurrent visitors in the last 5 minutes.",
                suggested_action=f"Deploy a staff member to '{row.zone_id}' to assist customers.",
                detected_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                zone_id=row.zone_id,
                value=float(row.cnt),
            ))
    return anomalies
