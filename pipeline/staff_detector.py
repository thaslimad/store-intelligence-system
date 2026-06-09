"""
pipeline/staff_detector.py — Heuristic staff detection using duration and appearance.

Staff are classified using two signals:
  1. Duration: tracks present for >80% of clip duration are likely staff
  2. Colour: uniform/high-saturation solid colour tops (staff uniform heuristic)

This is a lightweight heuristic — not a trained classifier — designed
to work without labelled training data.
"""

from __future__ import annotations

import cv2
import numpy as np
from typing import Dict, List, Optional, Set


class StaffDetector:
    """
    Heuristic staff detector based on:
      - Long track duration (>= DURATION_RATIO of total frames)
      - Low colour variance (uniform appearance — staff uniform)
    """

    DURATION_RATIO = 0.75      # present for >= 75% of clip = staff
    MIN_VARIANCE_THRESHOLD = 40  # lower variance = more uniform = staff

    def __init__(self, total_frames: int):
        self.total_frames = total_frames
        self._track_frame_counts: Dict[int, int] = {}
        self._track_appearance_samples: Dict[int, List[np.ndarray]] = {}
        self._staff_ids: Set[int] = set()
        self._finalized = False

    def update(self, track_id: int, frame_idx: int, frame: np.ndarray, bbox) -> None:
        """Update track duration counter and sample appearance."""
        self._track_frame_counts[track_id] = self._track_frame_counts.get(track_id, 0) + 1

        # Sample appearance every 30 frames
        if frame_idx % 30 == 0:
            x1, y1, x2, y2 = map(int, bbox)
            h, w = frame.shape[:2]
            x1, y1 = max(0, x1), max(0, y1)
            x2, y2 = min(w, x2), min(h, y2)
            if x2 > x1 and y2 > y1:
                crop = frame[y1:y2, x1:x2]
                if track_id not in self._track_appearance_samples:
                    self._track_appearance_samples[track_id] = []
                self._track_appearance_samples[track_id].append(crop)

    def finalize(self) -> None:
        """Run final classification after clip processing is complete."""
        for track_id, count in self._track_frame_counts.items():
            if self.total_frames > 0 and count / self.total_frames >= self.DURATION_RATIO:
                self._staff_ids.add(track_id)
                continue

            # Check colour uniformity (uniform top = staff uniform)
            samples = self._track_appearance_samples.get(track_id, [])
            if samples:
                variances = []
                for crop in samples[:5]:
                    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
                    sat_channel = hsv[:, :, 1].astype(float)
                    variances.append(np.var(sat_channel))
                avg_variance = np.mean(variances) if variances else 999
                if avg_variance < self.MIN_VARIANCE_THRESHOLD:
                    self._staff_ids.add(track_id)

        self._finalized = True

    def is_staff(self, track_id: int) -> bool:
        """Return True if the track is classified as staff."""
        return track_id in self._staff_ids

    def get_confidence(self, track_id: int) -> float:
        """Return a rough confidence for a staff classification."""
        if track_id not in self._staff_ids:
            return 0.0
        count = self._track_frame_counts.get(track_id, 0)
        if self.total_frames > 0:
            ratio = count / self.total_frames
            return min(0.5 + ratio * 0.5, 0.99)
        return 0.85
