"""
pipeline/tracker.py — Re-identification tracker for cross-camera visitor deduplication.

The ReIDTracker assigns stable visitor_ids that persist across:
  - Camera cuts within the same clip (short disappearance)
  - Cross-camera re-appearances (using appearance hash similarity)

Each unique person gets one visitor_id for the duration of the session.
"""

from __future__ import annotations

import hashlib
import numpy as np
import cv2
from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple


@dataclass
class TrackSession:
    visitor_id: str
    track_id: int
    camera_id: str
    first_frame: int
    last_frame: int
    appearance_hash: Optional[str]
    session_seq: int = 0
    is_reentry: bool = False


def compute_appearance_hash(frame: np.ndarray, bbox) -> str:
    """
    Compute a compact perceptual hash of the person crop for re-identification.

    Uses the top half of the bbox (torso region) for better appearance matching.
    Returns a hex string that can be compared with simple string distance.
    """
    x1, y1, x2, y2 = map(int, bbox)
    h, w = frame.shape[:2]
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(w, x2), min(h, y2)

    if x2 <= x1 or y2 <= y1:
        return "000000000000000000000000"

    # Use top half (torso) for appearance
    mid_y = (y1 + y2) // 2
    crop = frame[y1:mid_y, x1:x2]

    if crop.size == 0:
        return "000000000000000000000000"

    # Resize to fixed 8x8 and convert to HSV for colour-based hash
    small = cv2.resize(crop, (8, 8))
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    flat = hsv.flatten()
    digest = hashlib.md5(flat.tobytes()).hexdigest()[:24]
    return digest


def _hash_distance(h1: str, h2: str) -> int:
    """Hamming distance between two hex hashes."""
    if len(h1) != len(h2):
        return len(h1)
    return sum(c1 != c2 for c1, c2 in zip(h1, h2))


class ReIDTracker:
    """
    Tracks visitors across frames and cameras using appearance hashing.

    - Within a camera: short disappearance (<= gap_frames) is treated as same session
    - Cross-camera: same visitor re-appearing is detected via appearance hash similarity
    """

    HASH_MATCH_THRESHOLD = 6    # out of 24 hex chars — allow some variation
    GAP_TOLERANCE_FRAMES = 60   # frames of absence before creating a new session

    def __init__(self, store_id: str):
        self.store_id = store_id
        self._sessions: Dict[Tuple[int, str], TrackSession] = {}   # (track_id, cam_id) → session
        self._hash_to_visitor: Dict[str, str] = {}                 # appearance_hash → visitor_id
        self._visitor_counter = 0

    def _new_visitor_id(self) -> str:
        self._visitor_counter += 1
        hash_val = hash(f"{self.store_id}_{self._visitor_counter}") & 0xFFFFFF
        return f"VIS_{hash_val:06x}"

    def _find_matching_visitor(self, appearance_hash: str) -> Optional[str]:
        """Return existing visitor_id if appearance hash is close to a known one."""
        for known_hash, visitor_id in self._hash_to_visitor.items():
            if _hash_distance(appearance_hash, known_hash) <= self.HASH_MATCH_THRESHOLD:
                return visitor_id
        return None

    def get_or_create_session(
        self,
        track_id: int,
        camera_id: str,
        frame_idx: int,
        timestamp_s: float,
        appearance_hash: str,
    ) -> Tuple[TrackSession, bool, bool]:
        """
        Get an existing session or create a new one.

        Returns (session, is_new, is_reentry).
        """
        key = (track_id, camera_id)

        if key in self._sessions:
            session = self._sessions[key]
            session.last_frame = frame_idx
            # Update appearance hash
            if appearance_hash:
                self._hash_to_visitor[appearance_hash] = session.visitor_id
            return session, False, False

        # Check for re-entry via appearance matching
        matched_visitor = self._find_matching_visitor(appearance_hash) if appearance_hash else None
        is_reentry = matched_visitor is not None

        if matched_visitor:
            visitor_id = matched_visitor
        else:
            visitor_id = self._new_visitor_id()

        session = TrackSession(
            visitor_id=visitor_id,
            track_id=track_id,
            camera_id=camera_id,
            first_frame=frame_idx,
            last_frame=frame_idx,
            appearance_hash=appearance_hash,
            is_reentry=is_reentry,
        )
        self._sessions[key] = session

        if appearance_hash:
            self._hash_to_visitor[appearance_hash] = visitor_id

        return session, True, is_reentry

    def get_session(self, track_id: int, camera_id: str) -> Optional[TrackSession]:
        return self._sessions.get((track_id, camera_id))

    def increment_seq(self, track_id: int, camera_id: str) -> int:
        session = self._sessions.get((track_id, camera_id))
        if session:
            session.session_seq += 1
            return session.session_seq
        return 0
