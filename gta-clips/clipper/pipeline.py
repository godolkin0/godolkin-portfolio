"""The seven steps, in order, for one run. Safe to call as often as you like:
every step is idempotent and a lock stops two runs overlapping.

  signal in  -> new file in the watched folder (once it has stopped growing)
  normalise  -> hash (exact duplicates collapse), probe, attribute to a source
  classify   -> signals, highlight windows, near-duplicate check
  decide     -> gates.decide: ready / held / skipped / test
  act        -> render, caption, upload, Buffer draft or schedule, status sync
  notify     -> holds, failures, publishes
  log        -> every decision above, skips included
"""
from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from . import analyze, captions, gates, media, notify, render
from .config import Config
from .db import DB, now_iso
from .highlights import blend, pick, robust_z, to_bins
from .publish import Publisher

_run_lock = threading.Lock()


def open_db(cfg: Config) -> DB:
    return DB(cfg.state_dir / "clips.db")


# ------------------------------------------------------------------ signal in + normalise
def file_sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    return h.hexdigest()


def intake(cfg: Config, db: DB, ignore_stability: bool = False) -> int:
    icfg = cfg["intake"]
    inbox = cfg.path(icfg.get("inbox", "inbox"))
    archive = cfg.path(icfg.get("archive", "archive"))
    exts = {e.lower() for e in icfg.get("extensions", [".mp4"])}
    stable = int(icfg.get("stable_seconds", 60))
    seen = db.get("intake_seen", {})
    new = 0
    for p in sorted(inbox.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in exts:
            continue
        st = p.stat()
        sig = [st.st_size, int(st.st_mtime)]
        prev = seen.get(str(p))
        if not ignore_stability:
            # Stable = same size and mtime as a look at least `stable` seconds ago.
            # (Windows copies keep the old mtime, so mtime alone proves nothing.)
            if not prev or prev["sig"] != sig:
                seen[str(p)] = {"sig": sig, "at": time.time()}
                continue
            if time.time() - prev["at"] < stable:
                continue
        seen.pop(str(p), None)
        rel = p.relative_to(inbox).parts
        source_id = icfg.get("default_source", "me") if len(rel) == 1 else rel[0]
        story = any(part.lower() == "story" for part in rel[1:-1])
        sha = file_sha(p)
        rid = sha[:16]
        if db.one("SELECT 1 FROM recordings WHERE id = ?", (rid,)):
            dup = archive / "duplicates" / p.name
            dup.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), dup)
            db.log("normalise", "duplicate_recording", f"{p.name} is byte-identical to one already processed",
                   ref=rid)
            continue
        try:
            info = media.probe(p)
        except media.MediaError as e:
            bad = archive / "unreadable" / p.name
            bad.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), bad)
            db.log("normalise", "unreadable", f"{p.name}: {e}", level="error")
            notify.send(cfg, db, "unreadable_file", f"Could not read {p.name}; moved to archive/unreadable.")
            continue
        dest = archive / f"{rid}{p.suffix.lower()}"
        shutil.move(str(p), dest)
        db.x("INSERT INTO recordings(id, path, original_name, source_id, story_folder, size, duration, width, height, "
             "fps, has_audio, recorded_at, status, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (rid, str(dest), p.name, source_id, int(story), st.st_size, info["duration"], info["width"],
              info["height"], info["fps"], int(info["has_audio"]), info["recorded_at"], "new", now_iso(), now_iso()))
        db.log("signal_in", "new_recording", f"{p.name}: {info['duration']:.0f}s {info['width']}x{info['height']} "
               f"source={source_id}{' (story folder)' if story else ''}", ref=rid)
        new += 1
    db.set("intake_seen", seen)
    return new


# ------------------------------------------------------------------ classify + decide + act (render, caption)
def _transcribe(cfg: Config, db: DB, pcm: np.ndarray) -> analyze.Speech:
    scfg = cfg["speech"]
    if not scfg.get("enabled", True) or len(pcm) == 0:
        return analyze.Speech(segments=[])
    return analyze.transcribe(pcm, scfg.get("model", "base.en"), scfg.get("language", "en"),
                              lambda *a, **k: db.log(*a, **k))


def _hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def near_duplicate(db: DB, rec_id: str, fp: list[int]) -> str | None:
    """Console 'save recent gameplay' captures overlap. Same moment twice = post once."""
    if len(fp) < 3:
        return None
    since = (datetime.now(timezone.utc) - timedelta(days=21)).isoformat()
    for row in db.q("SELECT id, fingerprint FROM clips WHERE recording_id != ? AND created_at > ? AND fingerprint IS NOT NULL",
                    (rec_id, since)):
        other = [int(x, 16) for x in row["fingerprint"].split(",") if x]
        for off in range(-3, 4):
            pairs = [(fp[i], other[i + off]) for i in range(len(fp)) if 0 <= i + off < len(other)]
            if len(pairs) >= 3 and np.mean([_hamming(a, b) for a, b in pairs]) <= 8:
                return row["id"]
    return None


def process_recording(cfg: Config, db: DB, rec) -> dict:
    path = Path(rec["path"])
    info = {"width": rec["width"], "height": rec["height"], "fps": rec["fps"], "has_audio": bool(rec["has_audio"]),
            "duration": rec["duration"]}
    t0 = time.time()
    vs = analyze.video_signals(path)
    pcm = analyze.read_pcm(path) if info["has_audio"] else np.zeros(0, np.float32)
    aus = analyze.audio_signals(pcm, info["duration"]) if len(pcm) else None
    nbins = int(np.ceil(info["duration"] / analyze.BIN))
    loud = aus.loud_db if aus else np.full(nbins, -90, np.float32)
    onset = aus.onset if aus else np.zeros(nbins, np.float32)
    music = aus.music if aus else np.zeros(nbins, np.float32)
    speech = _transcribe(cfg, db, pcm)
    db.log("classify", "signals", f"{len(vs.t)} frames, {nbins} bins, {len(speech.segments)} speech segments "
           f"in {time.time() - t0:.0f}s", ref=rec["id"])

    motion_b = to_bins(vs.motion, nbins, np.mean)
    cut_b = to_bins(vs.cut, nbins, np.max)
    static = to_bins(vs.motion, nbins, np.max) < 0.8
    black = to_bins(vs.luma, nbins, np.mean) < 12
    letter_b = to_bins(vs.letterbox.astype(np.float32), nbins, np.mean) > 0.5
    excite, smask = analyze.speech_signal(speech, nbins, loud)
    # "Dead" = a menu or pause: still picture AND nothing being said AND quiet.
    # A parked camera while an NPC loses it next to you is not dead.
    quiet = (robust_z(loud) < 0.3) & (onset < 2) & ~smask
    dead = (static & quiet) | black
    score = blend(motion_b, onset, loud, cut_b, excite, smask, dead, cfg["highlights"].get("weights", {}))
    cuts = [float(t) for t, c in zip(vs.t, vs.cut) if c > 0.35]
    speech_lines = analyze.lines(speech)
    windows, skipped = pick(score, info["duration"], cfg["highlights"], speech_lines, cuts,
                            robust_z(motion_b), dead)
    for s in skipped:
        db.log("decide", f"skip_{s['reason']}", ", ".join(f"{k}={v}" for k, v in s.items() if k != "reason"),
               ref=rec["id"])
    if not windows:
        db.log("decide", "no_clips", "nothing in this recording cleared the bar", ref=rec["id"])

    source = cfg.sources.get(rec["source_id"])
    credit = (source or {}).get("credit") or None
    results = {"clips": 0, "held": 0, "ready": 0, "skipped": len(skipped)}
    for w in windows:
        clip_id = f"{rec['id'][:8]}-{int(w.start):05d}"
        if db.one("SELECT 1 FROM clips WHERE id = ?", (clip_id,)):
            continue
        b0, b1 = int(w.start / analyze.BIN), max(int(w.start / analyze.BIN) + 1, int(w.end / analyze.BIN))
        fp = [vs.dhash[s] for s in range(max(0, int(w.peak) - 3), min(len(vs.dhash), int(w.peak) + 4))]
        dup = near_duplicate(db, rec["id"], fp)
        if dup:
            db.log("decide", "skip_near_duplicate", f"same moment as clip {dup} (overlapping capture)", ref=clip_id)
            results["skipped"] += 1
            continue
        transcript = " ".join(s["text"] for s in speech_lines if s["end"] > w.start and s["start"] < w.end)
        words = [wd for s in speech.segments for wd in s["words"] if wd["end"] > w.start and wd["start"] < w.end]
        work = cfg.out_dir / "work" / clip_id
        work.mkdir(parents=True, exist_ok=True)

        # caption first: the hook is burned into the video
        ccfg = cfg["captions"]
        cap = None
        if cfg.secret("ANTHROPIC_API_KEY"):
            try:
                times = sorted(np.linspace(w.start + 0.5, w.end - 0.5, 6).tolist() + [w.peak])
                frames = [media.extract_frame(path, t, work / f"frame_{i}.jpg", width=768)
                          for i, t in enumerate(times)]
                cap = captions.claude_caption(frames, transcript, {
                    "length": w.length, "peak_at": w.peak - w.start,
                    "signals": f"category guess {w.category}, score {w.score}"}, ccfg)
                db.log("act", "caption_claude", cap["caption"], ref=clip_id, **cap.get("usage", {}))
            except Exception as e:
                db.log("act", "caption_fallback", f"Claude caption failed, using rules: {e}", ref=clip_id, level="warn")
                cap = None
        if cap is None:
            cap = captions.rule_caption(w.category, speech_lines, w.start, w.end, ccfg)
        tags = captions.hashtags(ccfg.get("hashtags", ["#gta6"]), cap["extra_tags"], int(ccfg.get("max_hashtags", 5)))
        full_caption = captions.compose(cap["caption"], tags, credit)

        out_path = cfg.out_dir / "clips" / f"{clip_id}.mp4"
        overlay_credit = credit if (source or {}).get("credit_overlay") else None
        r = render.render(path, info, w, vs.colE, words, work, out_path, cfg["render"], cap["hook"] or None,
                          overlay_credit)
        facts = {
            "source_id": rec["source_id"], "story_folder": bool(rec["story_folder"]),
            "recorded_at": rec["recorded_at"], "transcript": transcript,
            "music_score": round(float(np.percentile(music[b0:b1], 80)) if b1 > b0 else 0.0, 3),
            "music_hint": any(a < w.end and b > w.start for a, b in speech.music_hint),
            "cinematic_fraction": round(float(letter_b[b0:b1].mean()) if b1 > b0 else 0.0, 3),
            "caption_confidence": cap["confidence"], "model_flags": cap["flags"],
        }
        status, reasons = gates.decide(facts, source, cfg.raw, cfg.root, datetime.now(timezone.utc))
        db.x("INSERT INTO clips(id, recording_id, start, end, peak, score, category, layout, status, reasons, caption, "
             "hook, caption_source, caption_confidence, transcript, music_score, cinematic_fraction, fingerprint, "
             "video_path, poster_path, thumb_offset_ms, facts, created_at, updated_at) "
             "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             (clip_id, rec["id"], w.start, w.end, w.peak, w.score, cap["flags"].get("category") or w.category,
              r["layout"], status, json_dumps(reasons), full_caption, cap["hook"], cap["source"], cap["confidence"],
              transcript, facts["music_score"], facts["cinematic_fraction"], ",".join(f"{h:016x}" for h in fp),
              str(out_path), r["poster"], int((w.peak - w.start) * 1000),
              json_dumps({**facts, **w.facts, "render": r}), now_iso(), now_iso()))
        db.log("act", "clip_rendered", f"{w.start:.1f}-{w.end:.1f}s ({w.length:.0f}s) {r['layout']} "
               f"score={w.score} words={r['words']}", ref=clip_id)
        db.log("decide", f"clip_{status}", "; ".join(reasons) or "all checks passed", ref=clip_id)
        results["clips"] += 1
        results[status] = results.get(status, 0) + 1
        if status == "held":
            notify.send(cfg, db, "clip_held", f"Clip {clip_id} needs your review: {', '.join(reasons)}.\n"
                        f"Approve: python -m clipper approve {clip_id}", ref=clip_id)
        if status == "skipped":
            db.log("decide", "skip_model_weak", "caption model saw nothing worth posting", ref=clip_id)
    db.update("recordings", "id", rec["id"], status="done",
              reason=f"{results['clips']} clip(s), {results['skipped']} skipped")
    return results


def json_dumps(x) -> str:
    import json
    return json.dumps(x, default=str)


# ------------------------------------------------------------------ housekeeping
def purge_archive(cfg: Config, db: DB) -> None:
    days = int(cfg["intake"].get("raw_retention_days", 14))
    if days <= 0:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    for rec in db.q("SELECT id, path FROM recordings WHERE status = 'done' AND updated_at < ?", (cutoff,)):
        p = Path(rec["path"])
        if p.exists():
            p.unlink()
            db.update("recordings", "id", rec["id"], status="purged")
            db.log("log", "raw_purged", f"raw recording deleted after {days} days", ref=rec["id"])


# ------------------------------------------------------------------ one run
class Busy(Exception):
    pass


def run_once(cfg: Config, ignore_stability: bool = False) -> dict:
    if not _run_lock.acquire(blocking=False):
        raise Busy("a run is already in progress")
    lock_file = cfg.state_dir / "run.lock"
    try:
        if lock_file.exists() and time.time() - lock_file.stat().st_mtime < 3 * 3600:
            raise Busy(f"another process holds {lock_file}")
        lock_file.write_text(str(os.getpid()))
        return _run(cfg, ignore_stability)
    finally:
        lock_file.unlink(missing_ok=True)
        _run_lock.release()


def _run(cfg: Config, ignore_stability: bool) -> dict:
    media.require_ffmpeg()
    db = open_db(cfg)
    started = now_iso()
    summary = {"started": started, "ok": True, "new_recordings": 0, "clips": 0, "held": 0, "ready": 0,
               "test": 0, "skipped": 0, "posts_created": 0, "published": 0, "errors": [], "paused": db.paused}
    try:
        summary["new_recordings"] = intake(cfg, db, ignore_stability)
        for rec in db.q("SELECT * FROM recordings WHERE status = 'new' ORDER BY created_at"):
            try:
                res = process_recording(cfg, db, rec)
                for k in ("clips", "held", "ready", "test", "skipped"):
                    summary[k] += res.get(k, 0)
            except Exception as e:
                db.update("recordings", "id", rec["id"], status="error", reason=str(e)[:300])
                db.log("act", "recording_failed", str(e)[:300], ref=rec["id"], level="error",
                       trace=traceback.format_exc()[-2000:])
                summary["errors"].append(f"{rec['original_name']}: {e}")
                notify.send(cfg, db, "recording_failed", f"Processing {rec['original_name']} failed: {e}", ref=rec["id"])
        pub = Publisher(cfg, db)
        try:
            p = pub.publish_ready()
            summary["posts_created"] = p.get("created", 0) + p.get("reconciled", 0)
            s = pub.sync()
            summary["published"] = s.get("published", 0)
            pub.cleanup_media()
        except Exception as e:
            db.log("act", "publishing_error", str(e)[:300], level="error", trace=traceback.format_exc()[-2000:])
            summary["errors"].append(f"publishing: {e}")
            notify.send(cfg, db, "publishing_error", f"Publishing step failed: {e}")
        if pub.buffer and pub.buffer.limits:
            db.set("buffer_limits", {str(k): v for k, v in pub.buffer.limits.items()})
        purge_archive(cfg, db)
    except Exception as e:
        summary["ok"] = False
        summary["errors"].append(str(e))
        db.log("log", "run_failed", str(e)[:300], level="error", trace=traceback.format_exc()[-2000:])
        notify.send(cfg, db, "run_failed", f"Clip run failed: {e}")
    summary["finished"] = now_iso()
    summary["ok"] = summary["ok"] and not summary["errors"]
    db.set("last_run", summary)
    if summary["ok"]:
        db.set("last_ok_run", summary["finished"])
    db.log("log", "run_complete", f"new={summary['new_recordings']} clips={summary['clips']} held={summary['held']} "
           f"ready={summary['ready']} posted={summary['posts_created']} published={summary['published']} "
           f"errors={len(summary['errors'])}")
    return summary
