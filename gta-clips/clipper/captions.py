"""act, part 2: the post caption and the on-screen hook.

Rules first. With no API key the caption quotes what was actually said in the
clip, or uses a line that claims nothing specific, so it can never be wrong
about what happens. With ANTHROPIC_API_KEY set, Claude looks at frames from the
clip and writes something sharper, and also flags spoilers and in-game TV.
"""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from .analyze import EXCITED
from .render import mask

TEMPLATES = {
    "chase": ("Wait for the ending 👀", "WAIT FOR IT"),
    "moment": ("Wait for it 👀", "WAIT FOR IT"),
    "talk": ("Leonida never disappoints 💀", ""),
}


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip().strip('"').rstrip(",;:- ")
    return text[:1].upper() + text[1:]


def best_line(segments: list[dict], start: float, end: float) -> str | None:
    """The line worth quoting: a complete thought, excited if possible."""
    best, best_score = None, 0.0
    for s in segments:
        if s["end"] <= start or s["start"] >= end:
            continue
        text = s["text"].strip()
        n = len(text.split())
        if not 3 <= n <= 14:
            continue                                   # fragments like "My god," read as noise
        score = (len(EXCITED.findall(text)) + text.count("!") * 0.5 + text.count("?") * 0.3
                 + (0.3 if text.endswith((".", "!", "?")) else 0) + 0.2 * min(n, 8) / 8 + 0.1)
        if score > best_score:
            best, best_score = text, score
    return _clean(best) if best else None


def hashtags(base: list[str], extra: list[str], limit: int) -> list[str]:
    out: list[str] = []
    for tag in [*base, *extra]:
        tag = "#" + re.sub(r"[^a-z0-9_]", "", tag.lower().lstrip("#"))
        if len(tag) > 1 and tag not in out:
            out.append(tag)
    return out[:limit]


def compose(caption: str, tags: list[str], credit: str | None) -> str:
    text = caption.strip()
    if credit:
        text += f"\n\n{credit}"
    return f"{text}\n\n{' '.join(tags)}".strip()


def rule_caption(category: str, segments: list[dict], start: float, end: float, ccfg: dict) -> dict:
    line = best_line(segments, start, end)
    if line:
        caption, hook, conf = f"“{mask(line)}” 💀", "", 1.0
    else:
        caption, hook = TEMPLATES.get(category, TEMPLATES["moment"])
        conf = 0.8
    return {"caption": caption, "hook": hook, "extra_tags": [], "source": "rules", "confidence": conf,
            "flags": {}}


SCHEMA = {
    "type": "object",
    "properties": {
        "what_happens": {"type": "string", "description": "One factual sentence: what is visibly happening."},
        "caption": {"type": "string", "description": "Post caption, max 120 characters, no hashtags."},
        "hook": {"type": "string", "description": "On-screen hook for the first 2 seconds, max 4 words, or empty."},
        "extra_hashtags": {"type": "array", "items": {"type": "string"}, "description": "Up to 2 extra hashtags."},
        "category": {"type": "string", "enum": ["npc", "chase", "crash", "detail", "other"]},
        "spoiler_risk": {"type": "string", "enum": ["none", "low", "high"]},
        "spoiler_reason": {"type": "string"},
        "in_game_tv": {"type": "boolean", "description": "An in-game TV show, film or comedy set fills the screen."},
        "cinematic_cutscene": {"type": "boolean", "description": "Frames look like a story cutscene, not gameplay."},
        "weak": {"type": "boolean", "description": "Nothing worth posting is visible."},
        "confidence": {"type": "number", "description": "0 to 1: how sure you are the caption matches the clip."},
    },
    "required": ["what_happens", "caption", "hook", "extra_hashtags", "category", "spoiler_risk", "spoiler_reason",
                 "in_game_tv", "cinematic_cutscene", "weak", "confidence"],
    "additionalProperties": False,
}

SYSTEM = """You write captions for an unofficial GTA VI fan clips page on TikTok. The page posts
funny NPC encounters, chaotic chases and small details people miss. Voice: short, dry, a bit
chaotic, never cringe, English.

Accuracy rules, which outrank being funny:
- Describe only what the frames show or the transcript says. Never invent names, missions,
  locations, outcomes or anything that happens off-frame.
- No claims you cannot check: no "rarest", "first ever", "nobody noticed", "Rockstar hid".
- Never reveal or tease story events. Main character names alone are fine.
- No emoji spam: at most two emoji. No hashtags in the caption field.

You are also the spoiler and policy check. Flag spoiler_risk "high" for story cutscenes, mission
endings, character deaths or big reveals. Flag in_game_tv when an in-game TV show, film or
comedy set is the main thing on screen. Set weak when nothing interesting is visible."""


def claude_caption(frames: list[Path], transcript: str, facts: dict, ccfg: dict) -> dict:
    """Raises on any failure; the caller falls back to rules and logs why."""
    import anthropic

    client = anthropic.Anthropic()
    content: list[dict] = []
    for f in frames:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                    "data": base64.standard_b64encode(f.read_bytes()).decode()}})
    content.append({"type": "text", "text": (
        f"Frames above are in time order from one {facts['length']:.0f}s clip; the payoff is near "
        f"{facts['peak_at']:.0f}s. Detected: {facts['signals']}.\n"
        f"Transcript of speech in the clip (may be empty, may contain recognition errors):\n"
        f"{transcript or '(no speech)'}\n\nWrite the caption and run the checks.")})
    response = client.beta.messages.create(
        model=ccfg.get("model", "claude-opus-5-5"),
        max_tokens=4000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": ccfg.get("effort", "low"),
                       "format": {"type": "json_schema", "schema": SCHEMA}},
        system=SYSTEM,
        messages=[{"role": "user", "content": content}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("model declined to caption this clip")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("caption response was cut off")
    text = next(b.text for b in response.content if b.type == "text")
    data = json.loads(text)
    caption = data["caption"].strip()[:150]
    return {
        "caption": caption,
        "hook": data["hook"].strip()[:28],
        "extra_tags": data["extra_hashtags"][:2],
        "source": f"claude:{response.model}",
        "confidence": float(data["confidence"]),
        "flags": {k: data[k] for k in ("category", "spoiler_risk", "spoiler_reason", "in_game_tv",
                                       "cinematic_cutscene", "weak", "what_happens")},
        "usage": {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens},
    }
