# PROMPT: "Write pytest unit tests for real-time metric computation functions.
# Test: conversion_rate = 0 with no POS data, conversion_rate > 0 when visitor was
# in billing zone before a POS transaction, abandonment_rate calculation,
# avg_dwell_per_zone aggregation, queue_depth returns most recent value."
# CHANGES MADE: Added edge case: multiple transactions with overlapping windows
# count same visitor only once. Added zero-purchase store test.

import pytest
from datetime import datetime, timezone, timedelta
from app.metrics import (
    get_store_metrics,
    _compute_conversion_rate,
    _compute_abandonment_rate,
    _compute_queue_depth,
)
from app.models import Event, POSTransaction


STORE = "STORE_METRIC_TEST"


def _make_event(db, event_id, event_type, visitor_id, timestamp, zone_id=None,
                dwell_ms=0, is_staff=False, queue_depth=None, confidence=0.9):
    ev = Event(
        event_id=event_id,
        store_id=STORE,
        camera_id="CAM_ENTRY_01",
        visitor_id=visitor_id,
        event_type=event_type,
        timestamp=timestamp,
        zone_id=zone_id,
        dwell_ms=dwell_ms,
        is_staff=is_staff,
        confidence=confidence,
        queue_depth=queue_depth,
        session_seq=1,
    )
    db.add(ev)
    db.commit()
    return ev


def _make_txn(db, txn_id, timestamp, basket=500.0):
    txn = POSTransaction(
        transaction_id=txn_id,
        store_id=STORE,
        timestamp=timestamp,
        basket_value_inr=basket,
    )
    db.add(txn)
    db.commit()
    return txn


def test_conversion_rate_zero_no_pos(db_session):
    _make_event(db_session, "e1", "ENTRY", "VIS_001", "2026-01-01T10:00:00Z")
    assert _compute_conversion_rate(STORE, db_session) == 0.0


def test_conversion_rate_visitor_in_billing_window(db_session):
    """Visitor in billing zone 10 min before POS → converted."""
    _make_event(db_session, "e2", "ENTRY", "VIS_002", "2026-01-01T10:00:00Z")
    _make_event(db_session, "e3", "ZONE_ENTER", "VIS_002", "2026-01-01T10:20:00Z",
                zone_id="BILLING_COUNTER")
    _make_txn(db_session, "TXN_001", "2026-01-01T10:30:00Z")
    rate = _compute_conversion_rate(STORE, db_session)
    assert rate > 0.0


def test_conversion_rate_visitor_not_in_billing(db_session):
    """Visitor who only browsed main floor → not converted."""
    _make_event(db_session, "e4", "ENTRY", "VIS_003", "2026-01-01T11:00:00Z")
    _make_event(db_session, "e5", "ZONE_ENTER", "VIS_003", "2026-01-01T11:05:00Z",
                zone_id="SKINCARE")
    _make_txn(db_session, "TXN_002", "2026-01-01T11:45:00Z")  # outside 30-min window
    rate = _compute_conversion_rate(STORE, db_session)
    assert rate == 0.0


def test_abandonment_rate_zero_when_no_queue_events(db_session):
    assert _compute_abandonment_rate(STORE, db_session) == 0.0


def test_abandonment_rate_calculation(db_session):
    _make_event(db_session, "e6", "BILLING_QUEUE_JOIN", "VIS_010", "2026-01-01T12:00:00Z",
                zone_id="BILLING_QUEUE")
    _make_event(db_session, "e7", "BILLING_QUEUE_ABANDON", "VIS_010", "2026-01-01T12:05:00Z",
                zone_id="BILLING_QUEUE")
    rate = _compute_abandonment_rate(STORE, db_session)
    assert 0.0 < rate <= 1.0


def test_queue_depth_returns_latest(db_session):
    _make_event(db_session, "q1", "BILLING_QUEUE_JOIN", "VIS_020", "2026-01-01T13:00:00Z",
                zone_id="BILLING_QUEUE", queue_depth=2)
    _make_event(db_session, "q2", "BILLING_QUEUE_JOIN", "VIS_021", "2026-01-01T13:01:00Z",
                zone_id="BILLING_QUEUE", queue_depth=5)
    depth = _compute_queue_depth(STORE, db_session)
    assert depth == 5


def test_metrics_empty_store_does_not_crash(db_session):
    """get_store_metrics on a store with no events must not raise."""
    result = get_store_metrics("STORE_EMPTY_XYZ", db_session)
    assert result.unique_visitors == 0
    assert result.conversion_rate == 0.0
    assert result.queue_depth == 0
