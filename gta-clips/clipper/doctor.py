"""`python -m clipper doctor`: what works, what is absent, what is broken. No side effects
except one tiny test upload to your bucket when hosting is configured."""
from __future__ import annotations

import shutil
import tempfile
from pathlib import Path


def line(ok: bool | None, what: str, detail: str = "") -> None:
    mark = {True: "OK  ", False: "FAIL", None: "--  "}[ok]
    print(f"[{mark}] {what}{(': ' + detail) if detail else ''}")


def doctor(cfg) -> int:
    bad = 0
    for tool in ("ffmpeg", "ffprobe"):
        ok = shutil.which(tool) is not None
        line(ok, tool, "found" if ok else "missing: install ffmpeg and put it on PATH")
        bad += not ok
    try:
        import faster_whisper  # noqa: F401
        line(True, "speech (faster-whisper)", f"model {cfg['speech'].get('model')} downloads on first use")
    except ImportError:
        line(None, "speech", "faster-whisper not installed: no subtitles, no speech signal")
    line(None if not cfg.secret("ANTHROPIC_API_KEY") else True, "Claude captions",
         "ANTHROPIC_API_KEY set" if cfg.secret("ANTHROPIC_API_KEY") else "absent: rules write captions")
    for sid, s in cfg.sources.items():
        if s.get("kind") == "creator":
            pf = s.get("permission_file")
            ok = bool(pf) and (cfg.root / pf).exists()
            line(ok, f"source {sid}", "permission on file" if ok else "no permission file: its clips will be held")
            bad += not ok

    from .hosting import Host, verify_url
    host = Host(cfg)
    if not host.enabled:
        line(None, "hosting", host.why_disabled())
    else:
        try:
            with tempfile.TemporaryDirectory() as d:
                probe = Path(d) / "probe.mp4"
                import subprocess
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=1",
                                "-c:v", "libx264", "-movflags", "+faststart", str(probe)], check=True)
                key = f"{host.prefix}/_doctor/probe.mp4"
                url = host.upload(probe, key)
                ok, detail = verify_url(url, probe.stat().st_size)
                host.delete(key)
            line(ok, "hosting (R2 upload + public HTTPS fetch)", detail if not ok else url)
            bad += not ok
        except Exception as e:
            line(False, "hosting", f"{type(e).__name__}: {e}")
            bad += 1

    key = cfg.secret("BUFFER_API_KEY")
    if not key:
        line(None, "Buffer", "BUFFER_API_KEY absent: clips stop at 'ready'")
    else:
        from .buffer_api import Buffer, BufferError
        from .db import DB
        from .publish import Publisher
        try:
            pub = Publisher(cfg, DB(cfg.state_dir / "clips.db"))
            pub.db.set("buffer_channels", None)
            chans = pub.channels()
            for c in chans:
                line(True, f"Buffer channel {c['service']}", f"{c['name']} ({c['id']})"
                     + ("  WARNING: queue paused in Buffer" if c.get("queue_paused") else ""))
            lim = pub.buffer.limits
            if lim:
                line(True, "Buffer API budget", ", ".join(f"{r}/{q} left per {w // 3600 or 0.25}h"
                                                         for w, (r, q) in sorted(lim.items())))
        except BufferError as e:
            line(False, "Buffer", e.message)
            bad += 1
    mode = "AUTO-POST" if cfg["publishing"].get("auto_publish") else "DRAFTS (you approve in Buffer)"
    line(None, "publishing mode", mode)
    return 1 if bad else 0
