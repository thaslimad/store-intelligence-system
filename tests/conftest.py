# PROMPT: "Write a pytest conftest for a FastAPI app with SQLAlchemy.
# Use in-memory SQLite for test isolation. Override the app's get_db dependency.
# Provide fixtures: db session, test client, sample entry event dict."
# CHANGES MADE: Added sample_entry_event fixture. Fixed session scoping to function-level.

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.main import app
from app.database import get_db


@pytest.fixture(scope="function")
def db_engine():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(db_engine):
    Session = sessionmaker(bind=db_engine)
    session = Session()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="function")
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def sample_entry_event():
    return {
        "event_id": "test-entry-event-001",
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": "VIS_abc123",
        "event_type": "ENTRY",
        "timestamp": "2026-03-03T14:22:10Z",
        "zone_id": None,
        "dwell_ms": 0,
        "is_staff": False,
        "confidence": 0.91,
        "metadata": {
            "queue_depth": None,
            "sku_zone": None,
            "session_seq": 1,
        },
    }


# Legacy compatibility — keep SAMPLE_EVENTS for any tests that still import it
SAMPLE_EVENTS = [
    {
        "event_id": "EVT-TEST-001",
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": "VIS-TEST-001",
        "event_type": "ENTRY",
        "timestamp": "2026-04-10T14:00:00Z",
        "is_staff": False,
        "confidence": 0.91,
        "metadata": {"session_seq": 1},
    },
    {
        "event_id": "EVT-TEST-002",
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_FLOOR_01",
        "visitor_id": "VIS-TEST-001",
        "event_type": "ZONE_ENTER",
        "timestamp": "2026-04-10T14:05:00Z",
        "zone_id": "SKINCARE",
        "dwell_ms": 0,
        "is_staff": False,
        "confidence": 0.85,
        "metadata": {"session_seq": 2},
    },
    {
        "event_id": "EVT-TEST-003",
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_BILLING_01",
        "visitor_id": "VIS-TEST-001",
        "event_type": "BILLING_QUEUE_JOIN",
        "timestamp": "2026-04-10T14:20:00Z",
        "zone_id": "BILLING_QUEUE",
        "is_staff": False,
        "confidence": 0.88,
        "metadata": {"session_seq": 3},
    },
    {
        "event_id": "EVT-TEST-004",
        "store_id": "STORE_BLR_002",
        "camera_id": "CAM_ENTRY_01",
        "visitor_id": "VIS-TEST-002",
        "event_type": "ENTRY",
        "timestamp": "2026-04-10T14:02:00Z",
        "is_staff": False,
        "confidence": 0.90,
        "metadata": {"session_seq": 1},
    },
]



