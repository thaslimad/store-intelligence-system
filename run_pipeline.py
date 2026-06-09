"""
run_pipeline.py
---------------
CLI entry point for the Store Intelligence detection pipeline.

Runs YOLOv8 + ByteTrack across all camera clips defined in store_layout.json,
emitting structured JSONL events for the analytics API.

Usage
-----
    python run_pipeline.py [options]

Options
-------
    --clips-dir DIR      Directory containing .mp4 clip files (default: dataset/)
    --layout FILE        Path to store_layout.json (default: data/store_layout.json)
    --output FILE        Output events.jsonl path (default: outputs/events.jsonl)
    --api-url URL        POST events to API endpoint in batches (optional)
    --realtime           Simulate real-time playback speed (optional)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline.detect import run_pipeline


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Store Intelligence — CCTV detection pipeline",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--clips-dir",
        default="dataset",
        help="Directory containing camera clip .mp4 files",
    )
    parser.add_argument(
        "--layout",
        default="data/store_layout.json",
        help="Path to store_layout.json",
    )
    parser.add_argument(
        "--output",
        default="outputs/events.jsonl",
        help="Output JSONL events file path",
    )
    parser.add_argument(
        "--api-url",
        default=None,
        help="API base URL to POST events (e.g. http://localhost:8000)",
    )
    parser.add_argument(
        "--realtime",
        action="store_true",
        help="Simulate real-time processing speed",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    clips_dir = str(Path(args.clips_dir).resolve())
    layout_path = str(Path(args.layout).resolve())
    output_path = str(Path(args.output).resolve())

    if not Path(clips_dir).exists():
        print(f"ERROR: clips directory not found: {clips_dir}", file=sys.stderr)
        sys.exit(1)

    if not Path(layout_path).exists():
        print(f"ERROR: store layout not found: {layout_path}", file=sys.stderr)
        sys.exit(1)

    print("=" * 60)
    print("  Store Intelligence — Detection Pipeline")
    print("=" * 60)
    print(f"  Clips dir    : {clips_dir}")
    print(f"  Layout       : {layout_path}")
    print(f"  Output       : {output_path}")
    print(f"  API URL      : {args.api_url or '(none)'}")
    print(f"  Realtime     : {args.realtime}")
    print("=" * 60)

    total = run_pipeline(
        clips_dir=clips_dir,
        layout_path=layout_path,
        output_path=output_path,
        api_url=args.api_url,
        realtime=args.realtime,
    )

    print()
    print("=" * 60)
    print(f"  Done. {total} events written to {output_path}")
    print("=" * 60)


if __name__ == "__main__":
    main()
