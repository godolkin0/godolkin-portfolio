"""notify: tell a person, where that person already is. Absent channels log only."""
from __future__ import annotations

import json
import urllib.request


def send(cfg, db, kind: str, text: str, ref: str | None = None, **data) -> None:
    sent_to = []
    ncfg = cfg["notify"]
    if ncfg.get("telegram") and cfg.secret("TELEGRAM_BOT_TOKEN") and cfg.secret("TELEGRAM_CHAT_ID"):
        try:
            body = json.dumps({"chat_id": cfg.secret("TELEGRAM_CHAT_ID"), "text": text,
                               "disable_web_page_preview": True}).encode()
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{cfg.secret('TELEGRAM_BOT_TOKEN')}/sendMessage",
                data=body, headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            sent_to.append("telegram")
        except Exception as e:
            db.log("notify", "telegram_failed", str(e), ref=ref, level="warn")
    if ncfg.get("webhook") and cfg.secret("NOTIFY_WEBHOOK_URL"):
        try:
            body = json.dumps({"kind": kind, "text": text, "ref": ref, **data}, default=str).encode()
            req = urllib.request.Request(cfg.secret("NOTIFY_WEBHOOK_URL"), data=body,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=15).read()
            sent_to.append("webhook")
        except Exception as e:
            db.log("notify", "webhook_failed", str(e), ref=ref, level="warn")
    db.log("notify", kind, text.splitlines()[0][:140], ref=ref, sent_to=sent_to or ["log_only"])
