"""Human decisions: pause, approve, reject, retry. Each one is logged with who did it."""
from __future__ import annotations

from .pipeline import open_db


class ActionError(Exception):
    pass


def set_paused(cfg, paused: bool, by: str = "cli") -> None:
    db = open_db(cfg)
    db.set("paused", paused)
    db.log("decide", "paused" if paused else "resumed", f"posting {'paused' if paused else 'resumed'} by {by}")


def _clip(db, clip_id: str):
    row = db.one("SELECT * FROM clips WHERE id = ?", (clip_id,))
    if not row:
        raise ActionError(f"no clip {clip_id}")
    return row


def approve(cfg, clip_id: str, by: str = "cli") -> str:
    db = open_db(cfg)
    c = _clip(db, clip_id)
    if c["status"] not in ("held", "skipped", "test"):
        raise ActionError(f"clip {clip_id} is {c['status']}, only held or skipped clips can be approved")
    src = db.one("SELECT r.source_id FROM recordings r WHERE r.id = ?", (c["recording_id"],))
    if src and cfg.sources.get(src["source_id"], {}).get("kind") == "test":
        raise ActionError("synthetic test clips are never published")
    db.update("clips", "id", clip_id, status="ready")
    db.log("decide", "approved", f"approved by {by}; overrides: {c['reasons']}", ref=clip_id)
    return "approved: it goes to Buffer on the next run"


def reject(cfg, clip_id: str, by: str = "cli") -> str:
    db = open_db(cfg)
    c = _clip(db, clip_id)
    if c["status"] in ("posted", "published"):
        raise ActionError("already in Buffer: delete it there (the next status check records that)")
    db.update("clips", "id", clip_id, status="rejected")
    db.log("decide", "rejected", f"rejected by {by}", ref=clip_id)
    return "rejected"


def retry(cfg, clip_id: str, by: str = "cli") -> str:
    db = open_db(cfg)
    c = _clip(db, clip_id)
    if c["status"] != "failed":
        raise ActionError(f"clip {clip_id} is {c['status']}, only failed clips can be retried")
    db.x("DELETE FROM posts WHERE clip_id = ? AND state IN ('failed','error')", (clip_id,))
    db.update("clips", "id", clip_id, status="ready")
    db.log("decide", "retry_requested", f"retry requested by {by}", ref=clip_id)
    return "queued for retry on the next run"
