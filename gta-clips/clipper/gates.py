"""decide: one pure function picks what happens to each finished clip.

Outcomes:
  ready    cleared to go to Buffer (as a draft or scheduled, per auto_publish)
  held     waits in the review queue with every reason listed
  skipped  not worth posting (logged, never silently dropped)
  test     synthetic sample: rendered and captioned, never published
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path


def rights(source_id: str, source: dict | None, root: Path, service: str, today: date) -> list[str]:
    if source is None:
        return [f"rights:unknown_source:{source_id}"]
    kind = source.get("kind")
    if kind in ("own", "test"):
        return []
    if kind != "creator":
        return [f"rights:unknown_kind:{kind}"]
    reasons = []
    for field in ("handle", "credit", "permission_file", "platforms", "allows_editing"):
        if source.get(field) in (None, "", []):
            reasons.append(f"rights:missing:{field}")
    pf = source.get("permission_file")
    if pf and not (root / pf).exists():
        reasons.append("rights:permission_file_not_found")
    if source.get("platforms") and service not in source["platforms"]:
        reasons.append(f"rights:not_allowed_on:{service}")
    if source.get("allows_editing") is False:
        reasons.append("rights:editing_not_allowed")
    exp = source.get("expires")
    if exp and date.fromisoformat(str(exp)) < today:
        reasons.append("rights:permission_expired")
    return reasons


def decide(facts: dict, source: dict | None, cfg: dict, root: Path, now: datetime) -> tuple[str, list[str]]:
    review = cfg.get("review", {})
    service = cfg.get("publishing", {}).get("service", "tiktok")
    flags = facts.get("model_flags") or {}
    if flags.get("weak"):
        return "skipped", ["weak:model_saw_nothing_worth_posting"]

    reasons: list[str] = []
    if review.get("hold_unclear_rights", True):
        reasons += rights(facts["source_id"], source, root, service, now.date())

    release = cfg.get("page", {}).get("game_release")
    if release:
        rel = date.fromisoformat(release)
        rec = facts.get("recorded_at")
        rec_day = datetime.fromisoformat(rec.replace("Z", "+00:00")).date() if rec else None
        is_test = source is not None and source.get("kind") == "test"
        if not is_test and ((rec_day and rec_day < rel) or (rec_day is None and now.date() < rel)):
            reasons.append("release:pre_release_footage")

    if review.get("hold_spoilers", True):
        if facts.get("story_folder"):
            reasons.append("spoiler:story_folder")
        text = (facts.get("transcript") or "").lower()
        for kw in review.get("spoiler_keywords", []):
            if kw.lower() in text:
                reasons.append(f"spoiler:keyword:{kw}")
                break
        if facts.get("cinematic_fraction", 0) > review.get("max_cinematic_fraction", 0.5):
            reasons.append("spoiler:cinematic_bars")
        if flags.get("spoiler_risk") == "high" or flags.get("cinematic_cutscene"):
            reasons.append("spoiler:model_flag")

    if review.get("hold_in_game_tv", True) and flags.get("in_game_tv"):
        reasons.append("policy:in_game_tv")

    if review.get("hold_music", True):
        if facts.get("music_score", 0) >= review.get("music_threshold", 0.5):
            reasons.append(f"music:detected:{facts.get('music_score', 0):.2f}")
        elif facts.get("music_hint"):
            reasons.append("music:speech_model_heard_music")

    if facts.get("caption_confidence", 1.0) < review.get("min_caption_confidence", 0.6):
        reasons.append("caption:low_confidence")

    if source is not None and source.get("kind") == "test":
        return "test", reasons
    return ("held", reasons) if reasons else ("ready", [])
