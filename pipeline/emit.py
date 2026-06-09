"""
pipeline/emit.py — Event schema definition and JSONL event writer.

Defines the canonical StoreEvent Pydantic model and helpers
to construct and persist structured events to disk and optionally
stream them to the API in real-time.
"""

import uuid
import json
from datetime import datetime, timezone
from typing import Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class EventMetadata(BaseModel):
    queue_depth: Optional[int] = None
    sku_zone: Optional[str] = None
    session_seq: int = 0


class StoreEvent(BaseModel):
    event_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    store_id: str
    camera_id: str
    visitor_id: str
    event_type: str  # ENTRY|EXIT|ZONE_ENTER|ZONE_EXIT|ZONE_DWELL|BILLING_QUEUE_JOIN|BILLING_QUEUE_ABANDON|REENTRY
    timestamp: str   # ISO-8601 UTC
    zone_id: Optional[str] = None
    dwell_ms: int = 0
    is_staff: bool = False
    confidence: float = Field(ge=0.0, le=1.0)
    metadata: EventMetadata = Field(default_factory=EventMetadata)

    @field_validator("event_type")
    @classmethod
    def validate_event_type(cls, v: str) -> str:
        valid = {
            "ENTRY", "EXIT", "ZONE_ENTER", "ZONE_EXIT",
            "ZONE_DWELL", "BILLING_QUEUE_JOIN",
            "BILLING_QUEUE_ABANDON", "REENTRY"
        }
        if v not in valid:
            raise ValueError(f"Invalid event_type: {v}. Must be one of {valid}")
        return v

    @field_validator("timestamp")
    @classmethod
    def validate_timestamp(cls, v: str) -> str:
        datetime.fromisoformat(v.replace("Z", "+00:00"))
        return v

    def to_dict(self) -> dict:
        return self.model_dump()


class EventEmitter:
    """Writes structured events to a JSONL file and optionally POSTs to API."""

    def __init__(self, output_path: str, api_url: Optional[str] = None):
        self.output_path = output_path
        self.api_url = api_url
        self._buffer: List[Dict] = []
        self._file = open(output_path, "a", encoding="utf-8")
        self._api_buffer: List[Dict] = []
        self._api_batch_size = 50

    def emit(self, event: StoreEvent) -> None:
        """Write a single event to the JSONL file and optionally buffer for API POST."""
        line = json.dumps(event.to_dict(), ensure_ascii=False)
        self._file.write(line + "\n")
        self._file.flush()
        self._buffer.append(event.to_dict())

        if self.api_url:
            self._api_buffer.append(event.to_dict())
            if len(self._api_buffer) >= self._api_batch_size:
                self._flush_to_api()

    def _flush_to_api(self) -> None:
        if not self._api_buffer or not self.api_url:
            return
        try:
            import httpx
            r = httpx.post(
                f"{self.api_url}/events/ingest",
                json={"events": self._api_buffer},
                timeout=10.0,
            )
            r.raise_for_status()
        except Exception as e:
            pass  # API delivery is best-effort; events are always written to JSONL
        self._api_buffer = []

    def close(self) -> None:
        if self._api_buffer:
            self._flush_to_api()
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def frame_to_timestamp(clip_start_iso: str, frame_number: int, fps: float) -> str:
    """Convert clip-relative frame number to absolute ISO-8601 UTC timestamp."""
    clip_start = datetime.fromisoformat(clip_start_iso.replace("Z", "+00:00"))
    offset_seconds = frame_number / fps
    ts = clip_start.timestamp() + offset_seconds
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_visitor_id(track_id: int, store_id: str) -> str:
    """Generate a stable, human-readable visitor ID from tracking ID."""
    hash_val = hash(f"{store_id}_{track_id}") & 0xFFFFFF
    return f"VIS_{hash_val:06x}"
