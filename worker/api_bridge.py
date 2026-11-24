#!/usr/bin/env python3
"""JSON CLI bridge used by Next.js API routes to access the shared persistence layer."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from worker.db import get_store


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", type=Path, default=Path(os.environ.get("LOCAL_DATA_DIR", str(ROOT / "data"))))
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    p_get = sub.add_parser("get")
    p_get.add_argument("--meeting-id", required=True)

    p_create = sub.add_parser("create")
    p_create.add_argument("--title", required=True)
    p_create.add_argument("--audio-filename", required=True)
    p_create.add_argument("--storage-path", required=True)
    p_create.add_argument("--original-offset-sec", type=float, default=0.0)

    p_retry = sub.add_parser("retry")
    p_retry.add_argument("--meeting-id", required=True)

    p_act = sub.add_parser("review-action")
    p_act.add_argument("--action-id", required=True)
    p_act.add_argument("--status", choices=["unreviewed", "confirmed", "dismissed"], required=True)

    args = ap.parse_args()
    store = get_store(args.data_dir)

    if args.cmd == "list":
        with store._connect() as conn:
            rows = [dict(r) for r in conn.execute("SELECT * FROM meetings ORDER BY created_at DESC")]
        print(json.dumps({"meetings": rows}))
    elif args.cmd == "get":
        bundle = store.get_meeting_bundle(args.meeting_id)
        if bundle is None:
            print(json.dumps({"error": "not_found"}))
            sys.exit(2)
        print(json.dumps(bundle))
    elif args.cmd == "create":
        p = Path(args.storage_path)
        mid = store.create_meeting(
            title=args.title,
            audio_filename=args.audio_filename,
            storage_path=str(p),
            audio_sha256=sha256_file(p),
            original_offset_sec=args.original_offset_sec,
        )
        print(json.dumps(store.get_meeting_bundle(mid)))
    elif args.cmd == "retry":
        bundle = store.get_meeting_bundle(args.meeting_id)
        if bundle is None:
            print(json.dumps({"error": "not_found"}))
            sys.exit(2)
        store.update_meeting_status(args.meeting_id, "queued", error_message=None)
        print(json.dumps(store.get_meeting_bundle(args.meeting_id)))
    elif args.cmd == "review-action":
        ok = store.update_action_review_status(args.action_id, args.status)
        if not ok:
            print(json.dumps({"error": "not_found"}))
            sys.exit(2)
        print(json.dumps({"action_id": args.action_id, "review_status": args.status}))


if __name__ == "__main__":
    main()
