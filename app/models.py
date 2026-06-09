"""
app/models.py — SQLAlchemy ORM models and Pydantic API schemas.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional, List
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import (
    Column, String, Integer, Float, Boolean, DateTime, Index
)
from sqlalchemy.sql import func

from app.database import Base


# ─── SQLAlchemy ORM Models ─────────────────────────────────────────────────────

class Event(Base):
    """Stores all ingest events — indexed for fast metric queries."""
    __tablename__ = "events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(36), unique=True, nullable=False, index=True)
    store_id = Column(String(50), nullable=False, index=True)
    camera_id = Column(String(50), nullable=False)
    visitor_id = Column(String(50), nullable=False, index=True)
    event_type = Column(String(30), nullable=False, index=True)
    timestamp = Column(String(30), nullable=False, index=True)
    zone_id = Column(String(50), nullable=True)
    dwell_ms = Column(Integer, default=0)
    is_staff = Column(Boolean, default=False)
    confidence = Column(Float, default=1.0)
    queue_depth = Column(Integer, nullable=True)
    sku_zone = Column(String(50), nullable=True)
    session_seq = Column(Integer, default=0)
    ingested_at = Column(DateTime, default=func.now())

    __table_args__ = (
        Index("ix_events_store_type", "store_id", "event_type"),
        Index("ix_events_store_visitor", "store_id", "visitor_id"),
        Index("ix_events_store_ts", "store_id", "timestamp"),
    )


class POSTransaction(Base):
    """Stores POS transactions for conversion rate correlation."""
    __tablename__ = "pos_transactions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    transaction_id = Column(String(50), unique=True, nullable=False)
    store_id = Column(String(50), nullable=False, index=True)
    timestamp = Column(String(30), nullable=False)
    basket_value_inr = Column(Float, default=0.0)

    __table_args__ = (
        Index("ix_pos_store_ts", "store_id", "timestamp"),
    )


# ─── Pydantic Schemas ──────────────────────────────────────────────────────────

VALID_EVENT_TYPES = {
    "ENTRY", "EXIT", "ZONE_ENTER", "ZONE_EXIT",
    "ZONE_DWELL", "BILLING_QUEUE_JOIN",
    "BILLING_QUEUE_ABANDON", "REENTRY"
}


class EventMetadataIn(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int = 0

    model_config = {"extra": "allow"}


class EventIn(BaseModel):
    """Pydantic schema for event ingestion — mirrors the detection pipeline output."""
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str
    timestamp: str
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    metadata: EventMetadataIn = Field(default_factory=EventMetadataIn)

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        if v not in VALID_EVENT_TYPES:
            raise ValueError(f"Invalid event_type '{v}'. Must be one of: {sorted(VALID_EVENT_TYPES)}")
        return v

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        try:
            datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"Invalid timestamp format: {v}. Expected ISO-8601 UTC.")
        return v

    @field_validator("store_id")
    @classmethod
    def validate_store_id(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("store_id cannot be empty.")
        return v


class IngestBatch(BaseModel):
    events: List[EventIn] = Field(max_length=500)


class IngestResponse(BaseModel):
    accepted: int
    rejected: int
    duplicate: int
    errors: List[dict] = []


# ─── API Response Schemas ──────────────────────────────────────────────────────

class ZoneDwellMetric(BaseModel):
    zone_id: str
    avg_dwell_seconds: float
    visit_count: int


class StoreMetrics(BaseModel):
    store_id: str
    unique_visitors: int
    conversion_rate: float
    avg_dwell_per_zone: List[ZoneDwellMetric]
    queue_depth: int
    abandonment_rate: float
    avg_basket_value_inr: float = 0.0
    computed_at: str


class FunnelStage(BaseModel):
    stage: str
    count: int
    drop_off_pct: float


class FunnelResponse(BaseModel):
    store_id: str
    stages: List[FunnelStage]
    computed_at: str


class HeatmapZone(BaseModel):
    zone_id: str
    normalised_score: float
    visit_count: int
    avg_dwell_seconds: float
    sku_zone: Optional[str]


class HeatmapResponse(BaseModel):
    store_id: str
    zones: List[HeatmapZone]
    data_confidence: bool
    computed_at: str


class Anomaly(BaseModel):
    anomaly_id: str
    anomaly_type: str
    severity: str
    description: str
    suggested_action: str
    detected_at: str
    zone_id: Optional[str] = None
    value: Optional[float] = None


class AnomaliesResponse(BaseModel):
    store_id: str
    anomalies: List[Anomaly]
    checked_at: str


class StoreHealth(BaseModel):
    store_id: str
    last_event_timestamp: Optional[str]
    lag_seconds: Optional[float]
    status: str


class HealthResponse(BaseModel):
    service_status: str
    database_status: str
    stores: List[StoreHealth]
    checked_at: str
