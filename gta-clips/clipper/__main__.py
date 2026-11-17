"""Command line. Run from the gta-clips folder:  python -m clipper <command>"""
from __future__ import annotations

import argparse
import json
import sys
import time

from . import actions, config


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="clipper", description="GTA VI clips engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one pass: intake, clip, caption, publish, sync")
    r.add_argument("--now", action="store_true", help="process inbox files immediately (skip the still-copying check)")
    w = sub.add_parser("watch", help="run forever, one pass every N seconds")
    w.add_argument("--every", type=int, default=60)
    sub.add_parser("serve", help="review page + API for n8n, runs passes when n8n asks")
    sub.add_parser("status", help="what is held, ready, scheduled, failed")
    sub.add_parser("pause", help="stop posting (clips still get made)")
    sub.add_parser("resume", help="resume posting")
    for name in ("approve", "reject", "retry"):
        p = sub.add_parser(name)
        p.add_argument("clip_id")
    sub.add_parser("doctor", help="check ffmpeg, keys, Buffer channel and hosting")
    sub.add_parser("buffer-channels", help="list Buffer channels and their ids")
    s = sub.add_parser("sample", help="generate synthetic test recordings into inbox/sample/")
    s.add_argument("--music", action="store_true", help="also make a variant with a music bed (should be held)")
    args = ap.parse_args(argv)
    cfg = config.load()

    if args.cmd == "run":
        from .pipeline import run_once
        print(json.dumps(run_once(cfg, ignore_stability=args.now), indent=2))
    elif args.cmd == "watch":
        from .pipeline import Busy, run_once
        print(f"Watching {cfg.path(cfg['intake']['inbox'])} every {args.every}s. Ctrl+C to stop.")
        while True:
            try:
                run_once(cfg)
            except Busy as e:
                print(f"skip: {e}")
            time.sleep(args.every)
    elif args.cmd == "serve":
        from .server import serve
        serve(cfg)
    elif args.cmd == "status":
        from .server import status_payload
        print(json.dumps(status_payload(cfg), indent=2, default=str))
    elif args.cmd in ("pause", "resume"):
        actions.set_paused(cfg, args.cmd == "pause")
        print(f"posting {'paused' if args.cmd == 'pause' else 'resumed'}")
    elif args.cmd in ("approve", "reject", "retry"):
        try:
            print(getattr(actions, args.cmd)(cfg, args.clip_id))
        except actions.ActionError as e:
            print(f"error: {e}")
            return 1
    elif args.cmd == "doctor":
        from .doctor import doctor
        return doctor(cfg)
    elif args.cmd == "buffer-channels":
        from .buffer_api import Buffer
        key = cfg.secret("BUFFER_API_KEY")
        if not key:
            print("BUFFER_API_KEY is not set in .env")
            return 1
        b = Buffer(key)
        for org in b.organizations():
            print(f"organization {org['id']}  {org['name']}")
            for ch in b.channels(org["id"]):
                flags = " DISCONNECTED" if ch.get("isDisconnected") else ""
                print(f"  {ch['service']:<10} {ch['id']}  {ch.get('displayName') or ch.get('name')}{flags}")
    elif args.cmd == "sample":
        from .sample import make_samples
        for p in make_samples(cfg, music=args.music):
            print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
