"""act + notify for publishing: Buffer drafts or scheduled posts, kept honest.

Duplicate prevention, in layers:
  1. one row per (clip, channel) with a UNIQUE constraint, written BEFORE the API call
  2. a call that may have landed (timeout, 5xx) is reconciled against Buffer's own
     list of recent posts on that channel before anything is re-sent
  3. Buffer's DuplicateError is treated as "find it and adopt it", never "retry"
"""
from __future__ import annotations

import json
import random
import secrets
import shutil
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from . import notify
from .buffer_api import Buffer, BufferError
from .db import now_iso
from .hosting import Host, sha256_file, verify_url

OPEN_STATES = ("creating", "unknown", "retry", "waiting", "draft", "scheduled", "sending", "needs_approval")
MAX_ATTEMPTS = 6


def _utc(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def _norm(text: str) -> str:
    return " ".join((text or "").split())


class Publisher:
    def __init__(self, cfg, db):
        self.cfg, self.db = cfg, db
        self.pcfg = cfg["publishing"]
        self.host = Host(cfg)
        key = cfg.secret("BUFFER_API_KEY")
        self.buffer = Buffer(key) if key else None
        self.now = datetime.now(timezone.utc)

    # ------------------------------------------------------------ helpers
    def absent_reason(self) -> str | None:
        if not self.buffer:
            return "BUFFER_API_KEY not set"
        if not self.host.enabled:
            return self.host.why_disabled()
        return None

    def channels(self) -> list[dict]:
        cached = self.db.get("buffer_channels")
        if cached and cached.get("fetched_at", "") > (self.now - timedelta(hours=12)).isoformat():
            return cached["channels"]
        orgs = self.buffer.organizations()
        if not orgs:
            raise BufferError("permanent", "no Buffer organization on this account")
        org = orgs[0]["id"]
        wanted = [self.pcfg.get("service", "tiktok"), *self.pcfg.get("extra_services", [])]
        pinned = self.cfg.secret("BUFFER_CHANNEL_ID")
        chosen = []
        for ch in self.buffer.channels(org):
            ok_service = ch["service"] in wanted
            if pinned and ch["service"] == self.pcfg.get("service", "tiktok"):
                ok_service = ch["id"] == pinned
            if ok_service and not ch.get("isDisconnected") and not ch.get("isLocked"):
                if all(c["service"] != ch["service"] for c in chosen):
                    chosen.append({"id": ch["id"], "service": ch["service"], "name": ch.get("name"), "org": org,
                                   "queue_paused": ch.get("isQueuePaused")})
        self.db.set("buffer_channels", {"fetched_at": self.now.isoformat(), "channels": chosen})
        if not chosen:
            raise BufferError("auth", f"no connected Buffer channel for {wanted}. Connect it in Buffer -> Channels.")
        return chosen

    def _local_day_bounds(self) -> tuple[str, str]:
        tz = self.cfg.tz
        today = self.now.astimezone(tz).date()
        start = datetime.combine(today, time.min, tz).astimezone(timezone.utc)
        return start.isoformat(), (start + timedelta(days=1)).isoformat()

    def _next_slot(self, taken: set[str]) -> str:
        tz = self.cfg.tz
        earliest = self.now + timedelta(minutes=int(self.pcfg.get("min_lead_minutes", 45)))
        release = self.cfg["page"].get("game_release")
        if release:
            earliest = max(earliest, datetime.combine(date.fromisoformat(release), time(9, 0), tz).astimezone(timezone.utc))
        day = earliest.astimezone(tz).date()
        for _ in range(30):
            for hhmm in self.pcfg.get("slots", ["18:10"]):
                h, m = map(int, hhmm.split(":"))
                slot = datetime.combine(day, time(h, m), tz).astimezone(timezone.utc)
                iso = slot.replace(microsecond=0).isoformat().replace("+00:00", "Z")
                if slot >= earliest and iso not in taken:
                    return iso
            day += timedelta(days=1)
        raise BufferError("wait", "no free slot in the next 30 days")

    # ------------------------------------------------------------ media
    def ensure_media(self, clip) -> str | None:
        local = Path(clip["video_path"])
        size = local.stat().st_size
        key = clip["media_key"]
        if not key:
            key = self.host.key_for(secrets.token_urlsafe(16), clip["id"])
            self.db.update("clips", "id", clip["id"], media_key=key)
        url = self.host.url_for(key)
        if clip["media_url"] == url and clip["media_verified_at"]:
            return url
        self.host.upload(local, key)
        ok, detail = verify_url(url, size, expected_sha256=sha256_file(local))
        if not ok:
            self.db.log("act", "media_verify_failed", f"{url}: {detail}", ref=clip["id"], level="error")
            notify.send(self.cfg, self.db, "media_unreachable",
                        f"Clip {clip['id']} uploaded but its public URL does not serve it ({detail}). "
                        f"Check hosting.public_base_url and that the bucket has public access.", ref=clip["id"])
            return None
        self.db.update("clips", "id", clip["id"], media_url=url, media_size=size, media_verified_at=now_iso())
        self.db.log("act", "media_uploaded", f"verified {size // 1024} KB at public URL", ref=clip["id"])
        return url

    # ------------------------------------------------------------ publishing
    def publish_ready(self) -> dict:
        stats = {"created": 0, "waiting": 0, "failed": 0}
        ready = self.db.q("SELECT * FROM clips WHERE status = 'ready' ORDER BY score DESC, created_at")
        retry_rows = self.db.q(f"SELECT * FROM posts WHERE state IN ('unknown','retry','waiting','creating')")
        if not ready and not retry_rows:
            return stats
        if self.db.paused:
            self.db.log("decide", "publishing_paused", f"{len(ready)} clip(s) ready, posting is paused")
            return stats
        release = self.cfg["page"].get("game_release")
        if release and self.now.astimezone(self.cfg.tz).date() < date.fromisoformat(release):
            self.db.log("decide", "waiting_for_release", f"{len(ready)} clip(s) ready, nothing posts before {release}")
            return stats
        why = self.absent_reason()
        if why:
            self.db.log("decide", "publishing_absent", f"{len(ready)} clip(s) ready, not posting: {why}", level="warn")
            return stats
        channels = self.channels()
        day0, day1 = self._local_day_bounds()
        for clip in [*[self.db.one("SELECT * FROM clips WHERE id = ?", (r["clip_id"],)) for r in retry_rows], *ready]:
            if clip is None:
                continue
            posted_today = self.db.one(
                "SELECT COUNT(DISTINCT clip_id) n FROM posts WHERE created_at >= ? AND created_at < ? "
                "AND state NOT IN ('failed','deleted')", (day0, day1))["n"]
            pending = self.db.one(f"SELECT COUNT(*) n FROM posts WHERE state IN ({','.join('?' * len(OPEN_STATES[:-2]))})",
                                  OPEN_STATES[:-2])["n"]
            already = self.db.one("SELECT 1 FROM posts WHERE clip_id = ?", (clip["id"],))
            if not already and posted_today >= int(self.pcfg.get("max_posts_per_day", 3)):
                self.db.log("decide", "daily_cap", f"cap of {self.pcfg.get('max_posts_per_day')} reached, clip waits",
                            ref=clip["id"])
                stats["waiting"] += 1
                continue
            if not already and pending >= int(self.pcfg.get("max_pending_in_buffer", 8)):
                self.db.log("decide", "buffer_queue_full", "Buffer queue near its limit, clip waits", ref=clip["id"])
                stats["waiting"] += 1
                continue
            url = self.ensure_media(clip)
            if not url:
                stats["failed"] += 1
                continue
            for ch in channels:
                outcome = self._create_or_reconcile(clip, ch, url)
                stats[outcome] = stats.get(outcome, 0) + 1
            if self.db.one("SELECT 1 FROM posts WHERE clip_id = ? AND state IN ('draft','scheduled','sending','sent','needs_approval')",
                           (clip["id"],)):
                self.db.update("clips", "id", clip["id"], status="posted")
        return stats

    def _post_input(self, clip, ch: dict, url: str) -> dict:
        auto = bool(self.pcfg.get("auto_publish", False))
        inp = {
            "channelId": ch["id"],
            "text": clip["caption"],
            "schedulingType": "notification" if self.pcfg.get("notification_publishing") else "automatic",
            "mode": "addToQueue",
            "saveToDraft": not auto,
            "assets": [{"video": {"url": url, "metadata": {"thumbnailOffset": int(clip["thumb_offset_ms"] or 0)}}}],
        }
        if auto and self.pcfg.get("schedule") == "slots":
            taken = {r["due_at"] for r in self.db.q("SELECT due_at FROM posts WHERE due_at IS NOT NULL AND channel_id = ?",
                                                    (ch["id"],))}
            inp["mode"] = "customScheduled"
            inp["dueAt"] = self._next_slot(taken)
        if ch["service"] == "youtube":
            title = (clip["hook"] or clip["caption"].split("\n")[0])[:95]
            inp["metadata"] = {"youtube": {"title": title, "categoryId": "20", "privacy": "public",
                                           "madeForKids": False, "notifySubscribers": True}}
        elif ch["service"] == "instagram":
            inp["metadata"] = {"instagram": {"type": "reel", "shouldShareToFeed": True}}
        return inp

    def _create_or_reconcile(self, clip, ch: dict, url: str) -> str:
        row = self.db.one("SELECT * FROM posts WHERE clip_id = ? AND channel_id = ?", (clip["id"], ch["id"]))
        if row and row["state"] in ("draft", "scheduled", "sending", "sent", "needs_approval", "failed", "deleted"):
            return "exists"
        if row and row["next_attempt_at"] and _utc(row["next_attempt_at"]) > self.now:
            return "waiting"
        if row and row["state"] in ("unknown", "creating"):
            if self._reconcile(row, ch):
                return "reconciled"
        inp = self._post_input(clip, ch, url)
        if not row:
            self.db.x("INSERT INTO posts(clip_id, channel_id, service, state, text, media_url, created_at, updated_at) "
                      "VALUES(?,?,?,?,?,?,?,?)", (clip["id"], ch["id"], ch["service"], "creating", clip["caption"],
                                                  url, now_iso(), now_iso()))
            row = self.db.one("SELECT * FROM posts WHERE clip_id = ? AND channel_id = ?", (clip["id"], ch["id"]))
        attempts = row["attempts"] + 1
        self.db.update("posts", "id", row["id"], state="creating", attempts=attempts, text=clip["caption"])
        try:
            post = self.buffer.create_post(inp)
        except BufferError as e:
            return self._handle_error(row["id"], clip, ch, e, attempts)
        self._adopt(row["id"], post, clip)
        return "created"

    def _handle_error(self, post_row_id: int, clip, ch: dict, e: BufferError, attempts: int) -> str:
        if e.kind == "duplicate":
            row = self.db.one("SELECT * FROM posts WHERE id = ?", (post_row_id,))
            if self._reconcile(row, ch):
                return "reconciled"
            e = BufferError("permanent", f"Buffer reported a duplicate it then could not show: {e.message}")
        if e.kind in ("transient", "rate_limited", "ambiguous", "wait") and attempts < MAX_ATTEMPTS:
            if e.kind == "wait":
                delay = 3600
            elif e.retry_after:
                delay = e.retry_after
            else:
                delay = min(6 * 3600, 300 * 2 ** (attempts - 1)) + random.randint(0, 60)
            state = {"ambiguous": "unknown", "wait": "waiting"}.get(e.kind, "retry")
            nxt = (self.now + timedelta(seconds=delay)).replace(microsecond=0).isoformat()
            self.db.update("posts", "id", post_row_id, state=state, next_attempt_at=nxt, last_error=e.message[:500])
            self.db.log("act", f"post_{state}", f"{e.kind}, attempt {attempts}, next try {nxt}", ref=clip["id"],
                        level="warn")
            return "waiting"
        self.db.update("posts", "id", post_row_id, state="failed", last_error=e.message[:500])
        self.db.update("clips", "id", clip["id"], status="failed")
        notify.send(self.cfg, self.db, "post_failed",
                    f"Posting clip {clip['id']} to {ch['service']} failed and will not be retried automatically.\n"
                    f"Buffer said: {e.message[:300]}\nFix it, then run: python -m clipper retry {clip['id']}",
                    ref=clip["id"])
        return "failed"

    def _reconcile(self, row, ch: dict) -> bool:
        """Did a create that looked failed actually land? Match on exact text."""
        since = (_utc(row["created_at"]) - timedelta(minutes=10)).isoformat()
        try:
            found = self.buffer.posts(ch["org"], [ch["id"]], since)
        except BufferError as e:
            self.db.log("act", "reconcile_deferred", e.message, ref=row["clip_id"], level="warn")
            return False
        want = _norm(row["text"])
        claimed = {r["buffer_post_id"] for r in self.db.q("SELECT buffer_post_id FROM posts WHERE buffer_post_id IS NOT NULL")}
        for p in found:
            if _norm(p["text"]) == want and p["id"] not in claimed:
                self._adopt(row["id"], p, self.db.one("SELECT * FROM clips WHERE id = ?", (row["clip_id"],)))
                self.db.log("act", "reconciled", f"found the post already in Buffer ({p['id']}), not re-sending",
                            ref=row["clip_id"])
                return True
        return False

    def _adopt(self, post_row_id: int, post: dict, clip) -> None:
        state = post.get("status") or "scheduled"
        self.db.update("posts", "id", post_row_id, state=state, buffer_post_id=post["id"],
                       due_at=post.get("dueAt"), scheduling_type=post.get("schedulingType"),
                       next_attempt_at=None, last_error=None)
        what = "saved as a DRAFT in Buffer (preview, then Add to Queue)" if state == "draft" else \
            f"scheduled for {post.get('dueAt')}"
        notify.send(self.cfg, self.db, "post_created", f"Clip {clip['id']} {what}.\nCaption: {clip['caption'][:200]}",
                    ref=clip["id"], buffer_post_id=post["id"])
        if post.get("schedulingType") == "notification" or self.pcfg.get("notification_publishing"):
            self.manual_kit(clip, reason="Buffer will send a phone notification instead of auto-posting")

    def manual_kit(self, clip, reason: str) -> Path:
        d = self.cfg.out_dir / "manual" / clip["id"]
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy2(clip["video_path"], d / "video.mp4")
        (d / "caption.txt").write_text(clip["caption"] + "\n", encoding="utf-8")
        (d / "STEPS.txt").write_text(
            f"Why this needs a tap: {reason}.\n\n"
            "Fastest path (no Buffer needed):\n"
            "  1. Send video.mp4 to your phone (AirDrop, Google Drive, or Telegram to yourself).\n"
            "  2. Open caption.txt, copy all of it.\n"
            "  3. TikTok -> + -> Upload -> pick video.mp4 -> Next.\n"
            "  4. Paste the caption into the description box. Add a sound only if you want one.\n"
            "  5. Post.\n\n"
            "Buffer notification path:\n"
            "  1. Tap the Buffer push notification when it arrives.\n"
            "  2. In the Buffer app, copy the caption, then tap Open... to jump to TikTok.\n"
            "  3. Pick the video, paste the caption, add trending audio if you want, Post.\n",
            encoding="utf-8")
        notify.send(self.cfg, self.db, "manual_post_needed",
                    f"Clip {clip['id']} needs a manual tap: {reason}. Kit ready in {d}", ref=clip["id"])
        return d

    # ------------------------------------------------------------ status sync
    def sync(self) -> dict:
        stats = {"checked": 0, "published": 0, "errors": 0}
        open_rows = self.db.q("SELECT * FROM posts WHERE state IN ('draft','scheduled','sending','needs_approval')")
        if not open_rows or not self.buffer:
            return stats
        last = self.db.get("last_status_sync")
        overdue = any(r["due_at"] and _utc(r["due_at"]) < self.now - timedelta(minutes=10) for r in open_rows)
        gap = timedelta(minutes=int(self.cfg["sync"].get("min_minutes_between_status_checks", 120)))
        if last and _utc(last) > self.now - gap and not overdue:
            return stats
        if self.buffer.budget_low(float(self.cfg["sync"].get("api_budget_reserve", 0.15))):
            self.db.log("decide", "sync_skipped_budget", "Buffer API budget low, status check postponed", level="warn")
            return stats
        by_channel: dict[str, list] = {}
        for r in open_rows:
            by_channel.setdefault(r["channel_id"], []).append(r)
        channels = {c["id"]: c for c in self.channels()}
        for ch_id, rows in by_channel.items():
            ch = channels.get(ch_id)
            if not ch:
                continue
            since = (min(_utc(r["created_at"]) for r in rows) - timedelta(days=1)).isoformat()
            try:
                remote = {p["id"]: p for p in self.buffer.posts(ch["org"], [ch_id], since)}
            except BufferError as e:
                self.db.log("act", "sync_failed", e.message, level="warn")
                continue
            for r in rows:
                stats["checked"] += 1
                p = remote.get(r["buffer_post_id"])
                if p is None:
                    p = self.buffer.post(r["buffer_post_id"])
                if p is None:
                    self.db.update("posts", "id", r["id"], state="deleted", last_checked_at=now_iso())
                    self.db.update("clips", "id", r["clip_id"], status="rejected")
                    self.db.log("act", "post_deleted_in_buffer", "removed in Buffer: treated as rejected", ref=r["clip_id"])
                    continue
                self._apply_status(r, p, stats)
        self.db.set("last_status_sync", self.now.isoformat())
        self.keep_urls_alive()
        return stats

    def _apply_status(self, r, p: dict, stats: dict) -> None:
        state = p.get("status") or r["state"]
        fields = {"state": state, "due_at": p.get("dueAt"), "last_checked_at": now_iso(),
                  "scheduling_type": p.get("schedulingType")}
        if state == "sent":
            fields.update(sent_at=p.get("sentAt"), external_link=p.get("externalLink"))
        self.db.update("posts", "id", r["id"], **fields)
        if state == "sent" and r["state"] != "sent":
            stats["published"] += 1
            self.db.update("clips", "id", r["clip_id"], status="published")
            notify.send(self.cfg, self.db, "published", f"Clip {r['clip_id']} is live: {p.get('externalLink') or '(link pending)'}",
                        ref=r["clip_id"])
        elif state == "error" and r["state"] != "error":
            stats["errors"] += 1
            self.db.update("clips", "id", r["clip_id"], status="failed")
            msg = ((p.get("error") or {}).get("message")) or "no message"
            notify.send(self.cfg, self.db, "publish_error",
                        f"Buffer could not publish clip {r['clip_id']}: {msg}", ref=r["clip_id"])
        elif r["state"] == "draft" and state == "scheduled":
            self.db.log("act", "draft_approved", f"you approved it in Buffer, due {p.get('dueAt')}", ref=r["clip_id"])

    def keep_urls_alive(self) -> None:
        window = timedelta(minutes=int(self.cfg["sync"].get("verify_url_before_due_minutes", 180)))
        rows = self.db.q("SELECT p.*, c.video_path, c.media_key, c.media_size FROM posts p JOIN clips c ON c.id = p.clip_id "
                         "WHERE p.state IN ('scheduled','draft')")
        for r in rows:
            due = _utc(r["due_at"])
            if r["state"] == "scheduled" and due and due - self.now > window:
                continue
            ok, detail = verify_url(r["media_url"], r["media_size"] or Path(r["video_path"]).stat().st_size)
            if ok:
                continue
            self.db.log("act", "media_url_broken", detail, ref=r["clip_id"], level="error")
            if self.host.enabled and r["media_key"] and Path(r["video_path"]).exists():
                self.host.upload(Path(r["video_path"]), r["media_key"])
                ok, detail = verify_url(r["media_url"], Path(r["video_path"]).stat().st_size)
            if not ok:
                notify.send(self.cfg, self.db, "media_unreachable",
                            f"Clip {r['clip_id']} is due {r['due_at']} but its video URL fails ({detail}).",
                            ref=r["clip_id"])

    # ------------------------------------------------------------ cleanup
    def cleanup_media(self) -> None:
        if not self.host.enabled:
            return
        keep = timedelta(days=int(self.cfg["hosting"].get("keep_days_after_publish", 7)))
        rows = self.db.q("SELECT DISTINCT c.id, c.media_key FROM clips c JOIN posts p ON p.clip_id = c.id "
                         "WHERE c.media_key IS NOT NULL AND c.media_url IS NOT NULL")
        for r in rows:
            states = self.db.q("SELECT state, sent_at, updated_at FROM posts WHERE clip_id = ?", (r["id"],))
            if any(s["state"] in OPEN_STATES for s in states):
                continue
            last = max(_utc(s["sent_at"] or s["updated_at"]) for s in states)
            if self.now - last > keep:
                self.host.delete(r["media_key"])
                self.db.update("clips", "id", r["id"], media_url=None, media_verified_at=None)
                self.db.log("act", "media_deleted", "hosted copy removed after retention period", ref=r["id"])
