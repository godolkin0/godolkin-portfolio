"""Local review page + the HTTP API n8n calls. Standard library only.

Security: it serves rendered clips and the log, never raw recordings. Every
POST needs the X-Clipper-Token header when CLIPPER_TOKEN is set; with no token
set, it refuses to listen anywhere but 127.0.0.1 (fail closed).
"""
from __future__ import annotations

import html
import hmac
import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from . import actions
from .pipeline import Busy, open_db, run_once

_bg: dict = {"thread": None}


def start_background_run(cfg) -> bool:
    t = _bg.get("thread")
    if t and t.is_alive():
        return False

    def target():
        try:
            run_once(cfg)
        except Busy:
            pass

    _bg["thread"] = threading.Thread(target=target, daemon=True)
    _bg["thread"].start()
    return True


def status_payload(cfg) -> dict:
    db = open_db(cfg)
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM clips GROUP BY status")}
    posts = {r["state"]: r["n"] for r in db.q("SELECT state, COUNT(*) n FROM posts GROUP BY state")}
    last_ok = db.get("last_ok_run")
    stale_min = None
    if last_ok:
        stale_min = int((datetime.now(timezone.utc) - datetime.fromisoformat(last_ok)).total_seconds() // 60)
    footage = db.one("SELECT COALESCE(SUM(duration),0) s, COUNT(*) n FROM recordings")
    return {
        "paused": db.paused, "running": bool(_bg.get("thread") and _bg["thread"].is_alive()),
        "auto_publish": bool(cfg["publishing"].get("auto_publish")),
        "last_run": db.get("last_run"), "minutes_since_last_ok_run": stale_min,
        "clips": counts, "posts": posts,
        "footage": {"recordings": footage["n"], "minutes": round(footage["s"] / 60, 1)},
        "held": [dict(r) for r in db.q("SELECT id, reasons, caption, created_at FROM clips WHERE status='held' ORDER BY created_at DESC")],
        "failures": [dict(r) for r in db.q(
            "SELECT p.clip_id, p.service, p.state, p.last_error, p.updated_at FROM posts p "
            "WHERE p.state IN ('failed','error','retry','unknown','waiting') ORDER BY p.updated_at DESC LIMIT 30")],
        "errors": [dict(r) for r in db.q("SELECT ts, step, kind, ref, message FROM events WHERE level='error' "
                                          "ORDER BY id DESC LIMIT 20")],
        "buffer_limits": db.get("buffer_limits"),
    }


PAGE_CSS = """
:root{--bg:#0f1115;--fg:#e9ecf1;--mut:#9aa3b2;--card:#171a21;--line:#262b36;--acc:#ffd23f;--bad:#ff6b6b;--ok:#4ade80}
@media (prefers-color-scheme: light){:root{--bg:#f6f7f9;--fg:#14161b;--mut:#5a6372;--card:#fff;--line:#e3e6eb;--acc:#9a6b00;--bad:#c62828;--ok:#1b7f3b}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif;padding:16px}
h1{font-size:20px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 10px}.mut{color:var(--mut)}
.banner{padding:10px 12px;border:1px solid var(--line);border-radius:10px;background:var(--card);margin:12px 0}
.paused{border-color:var(--bad)}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:10px}
video{width:100%;aspect-ratio:9/16;background:#000;border-radius:8px}
.tag{display:inline-block;font-size:12px;padding:2px 7px;border-radius:99px;border:1px solid var(--line);margin:2px 4px 2px 0}
.tag.bad{border-color:var(--bad);color:var(--bad)}.tag.ok{border-color:var(--ok);color:var(--ok)}
pre{white-space:pre-wrap;font:13px/1.4 ui-monospace,monospace;margin:6px 0}
button{font:inherit;padding:6px 12px;border-radius:8px;border:1px solid var(--line);background:var(--bg);color:var(--fg);cursor:pointer;margin-right:6px}
button.primary{border-color:var(--acc);color:var(--acc)}table{width:100%;border-collapse:collapse;font-size:13px}
td,th{border-bottom:1px solid var(--line);padding:6px 4px;text-align:left;vertical-align:top}
.wrap{max-width:1100px;margin:0 auto}.tbl{overflow-x:auto}td{overflow-wrap:anywhere}input{font:inherit;padding:5px;border-radius:6px;border:1px solid var(--line);background:var(--card);color:var(--fg)}
"""


def page(cfg) -> str:
    db = open_db(cfg)
    st = status_payload(cfg)
    esc = html.escape
    clips = db.q("SELECT * FROM clips ORDER BY created_at DESC LIMIT 60")
    post_rows = {r["clip_id"]: r for r in db.q("SELECT * FROM posts ORDER BY id DESC")}
    cards = []
    for c in clips:
        reasons = json.loads(c["reasons"] or "[]")
        p = post_rows.get(c["id"])
        tag_cls = "bad" if c["status"] in ("held", "failed") else ("ok" if c["status"] in ("ready", "posted", "published") else "")
        btns = ""
        if c["status"] in ("held", "skipped"):
            btns += f'<button class="primary" onclick="act(\'approve\',\'{c["id"]}\')">Approve</button>'
        if c["status"] in ("held", "ready", "test"):
            btns += f'<button onclick="act(\'reject\',\'{c["id"]}\')">Reject</button>'
        if c["status"] == "failed":
            btns += f'<button class="primary" onclick="act(\'retry\',\'{c["id"]}\')">Retry</button>'
        post_line = (f'<div class="mut">Buffer: {esc(p["state"])} {esc(p["due_at"] or "")} '
                     f'{esc(p["last_error"] or "")}</div>') if p else ""
        cards.append(f"""<div class="card"><video controls preload="metadata" poster="/media/{c['id']}.jpg"
            src="/media/{c['id']}.mp4"></video>
            <div><span class="tag {tag_cls}">{esc(c['status'])}</span><span class="tag">{esc(c['category'] or '')}</span>
            <span class="tag">{c['end'] - c['start']:.0f}s</span><span class="tag">{esc(c['layout'] or '')}</span>
            <span class="tag">score {c['score']}</span></div>
            {''.join(f'<span class="tag bad">{esc(r)}</span>' for r in reasons)}
            <pre>{esc(c['caption'] or '')}</pre><div class="mut">caption by {esc(c['caption_source'] or '')} · {esc(c['id'])}</div>
            {post_line}<div style="margin-top:8px">{btns}</div></div>""")
    events = db.q("SELECT * FROM events ORDER BY id DESC LIMIT 60")
    ev_rows = "".join(f"<tr><td>{esc(e['ts'][11:19])}</td><td>{esc(e['step'])}</td><td>{esc(e['kind'])}</td>"
                      f"<td>{esc(e['ref'] or '')}</td><td>{esc(e['message'][:200])}</td></tr>" for e in events)
    fails = "".join(f"<tr><td>{esc(f['clip_id'])}</td><td>{esc(f['service'])}</td><td>{esc(f['state'])}</td>"
                    f"<td>{esc(f['last_error'] or '')}</td></tr>" for f in st["failures"]) or \
        '<tr><td colspan="4" class="mut">No failures.</td></tr>'
    lr = st["last_run"] or {}
    mode = "AUTO-POSTING" if st["auto_publish"] else "DRAFTS ONLY (you approve in Buffer)"
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Clips Control</title><style>{PAGE_CSS}</style></head><body><div class="wrap">
<h1>{esc(cfg['page'].get('name', 'Clips'))} control</h1>
<div class="mut">{st['footage']['minutes']} min of footage in, {sum(st['clips'].values())} clips made,
{st['clips'].get('held', 0)} waiting for you, {st['clips'].get('published', 0)} published.</div>
<div class="banner {'paused' if st['paused'] else ''}"><b>{'POSTING PAUSED' if st['paused'] else 'Posting on'}</b> · {mode}
 · last run {esc(str(lr.get('finished', 'never')))} {'(ok)' if lr.get('ok') else '(errors)' if lr else ''}
<div style="margin-top:8px"><button onclick="act('{'resume' if st['paused'] else 'pause'}')">{'Resume posting' if st['paused'] else 'Pause posting'}</button>
<button onclick="act('run')">Run now</button>
<input id="tok" placeholder="token (if set)" size="14"></div></div>
<h2>Clips</h2><div class="grid">{''.join(cards) or '<p class="mut">No clips yet. Drop a recording in the inbox folder.</p>'}</div>
<h2>Failures</h2><div class="tbl"><table><tr><th>clip</th><th>service</th><th>state</th><th>error</th></tr>{fails}</table></div>
<h2>Decision log</h2><div class="tbl"><table><tr><th>time</th><th>step</th><th>what</th><th>ref</th><th>detail</th></tr>{ev_rows}</table></div>
</div><script>
const t=document.getElementById('tok');try{{t.value=localStorage.getItem('tok')||''}}catch(e){{}}
async function act(a,id){{try{{localStorage.setItem('tok',t.value)}}catch(e){{}}
const url=id?`/api/clips/${{id}}/${{a}}`:`/api/${{a}}`;
const r=await fetch(url,{{method:'POST',headers:{{'X-Clipper-Token':t.value}}}});
if(!r.ok)alert(await r.text());setTimeout(()=>location.reload(),a==='run'?1500:200)}}
</script></body></html>"""


def make_handler(cfg):
    token = cfg.secret("CLIPPER_TOKEN")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else (json.dumps(body, default=str).encode()
                                                         if ctype == "application/json" else body.encode())
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                return self._send(200, page(cfg), "text/html; charset=utf-8")
            if path == "/api/status":
                return self._send(200, status_payload(cfg))
            if path.startswith("/media/"):
                name = Path(path).name
                clip_id, _, ext = name.rpartition(".")
                row = open_db(cfg).one("SELECT video_path, poster_path FROM clips WHERE id = ?", (clip_id,))
                f = Path(row["video_path"] if ext == "mp4" else row["poster_path"]) if row and ext in ("mp4", "jpg") else None
                if not f or not f.exists():
                    return self._send(404, {"error": "not found"})
                return self._send(200, f.read_bytes(), "video/mp4" if ext == "mp4" else "image/jpeg")
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if token and not hmac.compare_digest(self.headers.get("X-Clipper-Token", ""), token):
                return self._send(401, {"error": "bad or missing X-Clipper-Token"})
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            try:
                if parts == ["api", "run"]:
                    started = start_background_run(cfg)
                    return self._send(202, {"started": started, "already_running": not started})
                if parts in (["api", "pause"], ["api", "resume"]):
                    actions.set_paused(cfg, parts[1] == "pause", by="http")
                    return self._send(200, {"paused": parts[1] == "pause"})
                if len(parts) == 4 and parts[:2] == ["api", "clips"] and parts[3] in ("approve", "reject", "retry"):
                    msg = getattr(actions, parts[3])(cfg, parts[2], by="http")
                    return self._send(200, {"ok": True, "message": msg})
            except actions.ActionError as e:
                return self._send(409, {"error": str(e)})
            return self._send(404, {"error": "not found"})

    return H


def serve(cfg) -> None:
    import os
    host = os.environ.get("CLIPPER_HOST") or cfg["server"].get("host", "127.0.0.1")
    port = int(os.environ.get("CLIPPER_PORT") or cfg["server"].get("port", 8787))
    if host not in ("127.0.0.1", "localhost", "::1") and not cfg.secret("CLIPPER_TOKEN"):
        raise SystemExit("Refusing to listen on a non-loopback address without CLIPPER_TOKEN set in .env.")
    httpd = ThreadingHTTPServer((host, port), make_handler(cfg))
    print(f"Review page: http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/", flush=True)
    httpd.serve_forever()
