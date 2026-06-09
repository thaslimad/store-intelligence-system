"""
pipeline/detect.py — CCTV detection and event generation pipeline.

Architecture:
  1. Load YOLOv8n (auto GPU/CPU) for person detection.
  2. ByteTrack (via supervision) for multi-object tracking.
  3. Per-frame: classify zones, detect staff, check entry/exit.
  4. Emit structured events to events.jsonl.

Processing optimisations:
  - Stride: process every Nth frame (default N=2)
  - Confidence threshold: 0.20 — keep uncertain detections, flag with score
  - YOLOv8n chosen for speed on CPU; swap to yolov8m.pt for GPU

Edge cases handled:
  - Group entry: each tracked bbox = 1 person → N separate ENTRY events
  - Partial occlusion: low-confidence detections kept, flagged with score
  - Re-entry: ReIDTracker detects returning visitors via appearance hash
  - Staff: StaffDetector classifies using duration + colour heuristics
  - Cross-camera: ReIDTracker deduplicates via appearance matching
"""

from __future__ import annotations

import sys
import os
import json
import logging
import warnings
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np
from ultralytics import YOLO
import supervision as sv

sys.path.insert(0, str(Path(__file__).parent))

from emit import EventEmitter, StoreEvent, EventMetadata, frame_to_timestamp, make_visitor_id
from zone_classifier import ZoneClassifier, load_layout
from staff_detector import StaffDetector
from tracker import ReIDTracker, compute_appearance_hash

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s — %(message)s"
)
log = logging.getLogger("pipeline.detect")


# ── Constants ─────────────────────────────────────────────────────────────────

YOLO_CONF_THRESHOLD = 0.20
YOLO_IOU_THRESHOLD = 0.45
PERSON_CLASS_ID = 0
FRAME_STRIDE = 2
DWELL_EMIT_INTERVAL_S = 30
BILLING_QUEUE_THRESHOLD = 2
CLIP_START_BASE = "2026-04-10T14:00:00Z"


def _find_yolo_weights() -> str:
    """Find best available YOLO weights file."""
    candidates = [
        Path(__file__).parent.parent / "yolov8n.pt",
        Path(__file__).parent.parent / "yolov8m.pt",
        Path("yolov8n.pt"),
        Path("yolov8m.pt"),
    ]
    for p in candidates:
        if p.exists():
            return str(p)
    return "yolov8n.pt"  # triggers auto-download


# ── Clip configuration ────────────────────────────────────────────────────────

def build_clip_config(layout_path: str, clips_dir: str) -> List[Dict]:
    """Build processing config for each clip from store_layout.json."""
    layout = load_layout(layout_path)
    configs = []
    base_dt = datetime.fromisoformat(CLIP_START_BASE.replace("Z", "+00:00"))

    for store_id, store_data in layout["stores"].items():
        for camera_id, cam_data in store_data["cameras"].items():
            clip_file = cam_data["clip_file"]
            clip_path = os.path.join(clips_dir, clip_file)

            if not os.path.exists(clip_path):
                # Try case-insensitive match
                clips_path = Path(clips_dir)
                found = False
                if clips_path.exists():
                    for f in clips_path.iterdir():
                        if f.name.lower() == clip_file.lower():
                            clip_path = str(f)
                            found = True
                            break
                if not found:
                    log.warning(f"Clip not found: {clip_path}")
                    continue

            clip_start = base_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            configs.append({
                "clip_path": clip_path,
                "store_id": store_id,
                "camera_id": camera_id,
                "cam_data": cam_data,
                "clip_start": clip_start,
                "layout": layout,
            })

    return configs


# ── Per-camera processor ──────────────────────────────────────────────────────

class CameraProcessor:
    """Stateful processor for a single camera clip."""

    def __init__(self, config: dict, emitter: EventEmitter, reid_tracker: ReIDTracker):
        self.config = config
        self.emitter = emitter
        self.reid = reid_tracker
        self.store_id = config["store_id"]
        self.camera_id = config["camera_id"]
        self.clip_start = config["clip_start"]

        self.zone_clf = ZoneClassifier(config["layout"], config["store_id"], config["camera_id"])

        self._track_centroids: Dict[int, List[Tuple[float, float]]] = {}
        self._track_zone_enter_frame: Dict[int, Tuple[str, int]] = {}
        self._track_last_dwell_emit_frame: Dict[int, int] = {}
        self._track_has_entered: Set[int] = set()
        self._track_has_exited: Set[int] = set()
        self._billing_zone_tracks: Set[int] = set()
        self.staff_detector: Optional[StaffDetector] = None

    def process(self, model: YOLO, fps: float) -> int:
        """Process the full clip. Returns number of events emitted."""
        clip_path = self.config["clip_path"]
        cap = cv2.VideoCapture(clip_path)
        if not cap.isOpened():
            log.error(f"Cannot open clip: {clip_path}")
            return 0

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        log.info(f"Processing {self.camera_id} ({Path(clip_path).name}): {total_frames} frames @ {fps:.1f}fps")

        self.staff_detector = StaffDetector(total_frames)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            byte_tracker = sv.ByteTrack(
                track_activation_threshold=0.25,
                lost_track_buffer=50,
                minimum_matching_threshold=0.8,
                frame_rate=int(fps),
            )

        frame_idx = 0
        events_emitted = 0
        active_tracks_last_frame: Set[int] = set()

        while True:
            ret, frame = cap.read()
            if not ret:
                break

            if frame_idx % FRAME_STRIDE != 0:
                frame_idx += 1
                continue

            timestamp = frame_to_timestamp(self.clip_start, frame_idx, fps)
            timestamp_s = frame_idx / fps

            results = model(
                frame,
                classes=[PERSON_CLASS_ID],
                conf=YOLO_CONF_THRESHOLD,
                iou=YOLO_IOU_THRESHOLD,
                verbose=False,
            )

            detections = sv.Detections.from_ultralytics(results[0])
            if len(detections) == 0:
                frame_idx += 1
                active_tracks_last_frame = set()
                continue

            tracks = byte_tracker.update_with_detections(detections)
            h, w = frame.shape[:2]
            active_this_frame: Set[int] = set()

            for i in range(len(tracks)):
                track_id = int(tracks.tracker_id[i])
                bbox = tracks.xyxy[i]
                conf = float(tracks.confidence[i])

                active_this_frame.add(track_id)
                cx = ((bbox[0] + bbox[2]) / 2) / w
                cy = ((bbox[1] + bbox[3]) / 2) / h

                self.staff_detector.update(track_id, frame_idx, frame, bbox)
                app_hash = compute_appearance_hash(frame, bbox)

                session, is_new, is_reentry = self.reid.get_or_create_session(
                    track_id=track_id,
                    camera_id=self.camera_id,
                    frame_idx=frame_idx,
                    timestamp_s=timestamp_s,
                    appearance_hash=app_hash,
                )

                is_staff = self.staff_detector.is_staff(track_id)

                if self.zone_clf.is_entry_camera():
                    events_emitted += self._handle_entry_camera(
                        track_id, cx, cy, timestamp, frame_idx, fps,
                        session, is_new, is_reentry, is_staff, conf
                    )
                else:
                    events_emitted += self._handle_zone_camera(
                        track_id, cx, cy, timestamp, frame_idx, fps,
                        session, is_staff, conf
                    )

                if track_id not in self._track_centroids:
                    self._track_centroids[track_id] = []
                self._track_centroids[track_id].append((cx, cy))

            vanished = active_tracks_last_frame - active_this_frame
            for vid in vanished:
                events_emitted += self._handle_track_lost(vid, timestamp, frame_idx)

            active_tracks_last_frame = active_this_frame
            frame_idx += 1

        self.staff_detector.finalize()

        for track_id, (zone_id, enter_frame) in list(self._track_zone_enter_frame.items()):
            dwell_s = (frame_idx - enter_frame) / fps
            if dwell_s >= DWELL_EMIT_INTERVAL_S:
                session = self.reid.get_session(track_id, self.camera_id)
                if session:
                    self._emit_zone_dwell(session, zone_id, enter_frame, frame_idx, fps)
                    events_emitted += 1

        cap.release()
        log.info(f"  → {events_emitted} events from {self.camera_id}")
        return events_emitted

    def _handle_entry_camera(self, track_id, cx, cy, timestamp, frame_idx, fps,
                              session, is_new, is_reentry, is_staff, conf) -> int:
        events = 0
        entry_line_y = self.config["cam_data"].get("entry_line_y_ratio", 0.55)
        centroids = self._track_centroids.get(track_id, [])
        if len(centroids) < 2:
            return 0
        prev_cy = centroids[-1][1]

        if prev_cy < entry_line_y <= cy:
            if track_id not in self._track_has_entered:
                self._track_has_entered.add(track_id)
                event_type = "REENTRY" if is_reentry else "ENTRY"
                seq = self.reid.increment_seq(track_id, self.camera_id)
                self._emit(StoreEvent(
                    store_id=self.store_id, camera_id=self.camera_id,
                    visitor_id=session.visitor_id, event_type=event_type,
                    timestamp=timestamp, is_staff=is_staff, confidence=round(conf, 3),
                    metadata=EventMetadata(session_seq=seq),
                ))
                events += 1
        elif prev_cy >= entry_line_y > cy:
            if track_id not in self._track_has_exited:
                self._track_has_exited.add(track_id)
                seq = self.reid.increment_seq(track_id, self.camera_id)
                self._emit(StoreEvent(
                    store_id=self.store_id, camera_id=self.camera_id,
                    visitor_id=session.visitor_id, event_type="EXIT",
                    timestamp=timestamp, is_staff=is_staff, confidence=round(conf, 3),
                    metadata=EventMetadata(session_seq=seq),
                ))
                events += 1
        return events

    def _handle_zone_camera(self, track_id, cx, cy, timestamp, frame_idx, fps,
                             session, is_staff, conf) -> int:
        events = 0
        zone_info = self.zone_clf.classify(cx, cy)
        current_zone = zone_info.zone_id if zone_info else None
        prev_zone_data = self._track_zone_enter_frame.get(track_id)
        prev_zone = prev_zone_data[0] if prev_zone_data else None

        if current_zone != prev_zone:
            if prev_zone and prev_zone_data:
                enter_frame = prev_zone_data[1]
                dwell_ms = int((frame_idx - enter_frame) / fps * 1000)
                seq = self.reid.increment_seq(track_id, self.camera_id)
                self._emit(StoreEvent(
                    store_id=self.store_id, camera_id=self.camera_id,
                    visitor_id=session.visitor_id, event_type="ZONE_EXIT",
                    timestamp=timestamp, zone_id=prev_zone, dwell_ms=dwell_ms,
                    is_staff=is_staff, confidence=round(conf, 3),
                    metadata=EventMetadata(session_seq=seq),
                ))
                events += 1
                del self._track_zone_enter_frame[track_id]

                if prev_zone in ("BILLING_QUEUE", "BILLING_COUNTER") and track_id in self._billing_zone_tracks:
                    if current_zone is None or current_zone not in ("BILLING_QUEUE", "BILLING_COUNTER"):
                        abandon_seq = self.reid.increment_seq(track_id, self.camera_id)
                        self._emit(StoreEvent(
                            store_id=self.store_id, camera_id=self.camera_id,
                            visitor_id=session.visitor_id, event_type="BILLING_QUEUE_ABANDON",
                            timestamp=timestamp, zone_id=prev_zone, is_staff=is_staff,
                            confidence=round(conf, 3),
                            metadata=EventMetadata(session_seq=abandon_seq),
                        ))
                        events += 1
                        self._billing_zone_tracks.discard(track_id)

            if current_zone:
                self._track_zone_enter_frame[track_id] = (current_zone, frame_idx)
                seq = self.reid.increment_seq(track_id, self.camera_id)

                if zone_info and (zone_info.is_billing_queue or zone_info.is_billing):
                    self._billing_zone_tracks.add(track_id)
                    queue_depth = sum(
                        1 for tid, (zid, _) in self._track_zone_enter_frame.items()
                        if zid in ("BILLING_QUEUE", "BILLING_COUNTER")
                    )
                    self._emit(StoreEvent(
                        store_id=self.store_id, camera_id=self.camera_id,
                        visitor_id=session.visitor_id, event_type="BILLING_QUEUE_JOIN",
                        timestamp=timestamp, zone_id=current_zone, is_staff=is_staff,
                        confidence=round(conf, 3),
                        metadata=EventMetadata(queue_depth=queue_depth,
                                               sku_zone=zone_info.sku_zone if zone_info else None,
                                               session_seq=seq),
                    ))
                else:
                    self._emit(StoreEvent(
                        store_id=self.store_id, camera_id=self.camera_id,
                        visitor_id=session.visitor_id, event_type="ZONE_ENTER",
                        timestamp=timestamp, zone_id=current_zone, is_staff=is_staff,
                        confidence=round(conf, 3),
                        metadata=EventMetadata(sku_zone=zone_info.sku_zone if zone_info else None,
                                               session_seq=seq),
                    ))
                events += 1

        elif current_zone and track_id in self._track_zone_enter_frame:
            enter_frame = self._track_zone_enter_frame[track_id][1]
            last_dwell = self._track_last_dwell_emit_frame.get(track_id, enter_frame)
            if (frame_idx - last_dwell) / fps >= DWELL_EMIT_INTERVAL_S:
                total_dwell_ms = int((frame_idx - enter_frame) / fps * 1000)
                seq = self.reid.increment_seq(track_id, self.camera_id)
                self._emit(StoreEvent(
                    store_id=self.store_id, camera_id=self.camera_id,
                    visitor_id=session.visitor_id, event_type="ZONE_DWELL",
                    timestamp=timestamp, zone_id=current_zone, dwell_ms=total_dwell_ms,
                    is_staff=is_staff, confidence=round(conf, 3),
                    metadata=EventMetadata(sku_zone=zone_info.sku_zone if zone_info else None,
                                           session_seq=seq),
                ))
                events += 1
                self._track_last_dwell_emit_frame[track_id] = frame_idx
        return events

    def _handle_track_lost(self, track_id: int, timestamp: str, frame_idx: int) -> int:
        events = 0
        zone_data = self._track_zone_enter_frame.pop(track_id, None)
        if zone_data:
            zone_id, enter_frame = zone_data
            session = self.reid.get_session(track_id, self.camera_id)
            if session:
                dwell_ms = int((frame_idx - enter_frame) * 1000 / 30)
                seq = self.reid.increment_seq(track_id, self.camera_id)
                self._emit(StoreEvent(
                    store_id=self.store_id, camera_id=self.camera_id,
                    visitor_id=session.visitor_id, event_type="ZONE_EXIT",
                    timestamp=timestamp, zone_id=zone_id, dwell_ms=dwell_ms,
                    is_staff=self.staff_detector.is_staff(track_id) if self.staff_detector else False,
                    confidence=0.5,
                    metadata=EventMetadata(session_seq=seq),
                ))
                events += 1
        return events

    def _emit_zone_dwell(self, session, zone_id: str, enter_frame: int, current_frame: int, fps: float):
        dwell_ms = int((current_frame - enter_frame) / fps * 1000)
        self.emitter.emit(StoreEvent(
            store_id=self.store_id, camera_id=self.camera_id,
            visitor_id=session.visitor_id, event_type="ZONE_DWELL",
            timestamp=frame_to_timestamp(self.clip_start, current_frame, fps),
            zone_id=zone_id, dwell_ms=dwell_ms,
            is_staff=self.staff_detector.is_staff(session.track_id) if self.staff_detector else False,
            confidence=0.85,
        ))

    def _emit(self, event: StoreEvent):
        self.emitter.emit(event)


# ── Pipeline runner ───────────────────────────────────────────────────────────

def run_pipeline(
    clips_dir: str,
    layout_path: str,
    output_path: str,
    api_url: Optional[str] = None,
    realtime: bool = False,
) -> int:
    """Run the full detection pipeline across all camera clips."""
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    yolo_weights = _find_yolo_weights()
    log.info(f"Loading YOLO from {yolo_weights}")

    import torch
    device = "cuda" if torch.cuda.is_available() else "cpu"
    log.info(f"Using device: {device}")

    model = YOLO(yolo_weights)
    model.to(device)

    clip_configs = build_clip_config(layout_path, clips_dir)
    if not clip_configs:
        log.error(f"No clips found in {clips_dir}. Check store_layout.json clip_file paths.")
        return 0

    log.info(f"Processing {len(clip_configs)} camera clips → {output_path}")

    reid_trackers: Dict[str, ReIDTracker] = {}
    total_events = 0

    with EventEmitter(output_path, api_url=api_url) as emitter:
        for config in clip_configs:
            store_id = config["store_id"]
            if store_id not in reid_trackers:
                reid_trackers[store_id] = ReIDTracker(store_id)

            cap = cv2.VideoCapture(config["clip_path"])
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            cap.release()

            processor = CameraProcessor(config, emitter, reid_trackers[store_id])
            n = processor.process(model, fps)
            total_events += n

    log.info(f"Pipeline complete. {total_events} total events written to {output_path}")
    return total_events
