"""act, part 1: cut and edit one window into a vertical 9:16 MP4.

ffmpeg runs with the clip's work folder as its working directory and every
path relative, so Windows drive letters never meet ffmpeg's filter syntax.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import media
from .highlights import Window, crop_track

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
FONT_NAME = "Anton"
PROFANITY = re.compile(r"\b(f+u+c+k\w*|sh+i+t\w*|bitch\w*|cunt\w*|n+i+g+\w*|fag\w*|retard\w*|whore\w*|slut\w*)\b", re.I)


def mask(word: str) -> str:
    return PROFANITY.sub(lambda m: m.group(0)[0] + "*" * (len(m.group(0)) - 1), word)


def _ts(t: float) -> str:
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def chunk_words(words: list[dict], max_words: int = 3, max_chars: int = 16, pause: float = 0.35) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        if cur and (len(cur) >= max_words or sum(len(x["word"]) + 1 for x in cur) + len(w["word"]) > max_chars
                    or w["start"] - cur[-1]["end"] > pause):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def build_ass(words: list[dict], duration: float, W: int, H: int, hook: str | None,
              credit: str | None, profanity_mask: bool) -> str:
    sub_margin = int(H * 0.32)          # clear of TikTok's caption + buttons
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{FONT_NAME},{int(W * 0.12)},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,1,0,1,9,3,2,70,70,{sub_margin},1",
        f"Style: Hook,{FONT_NAME},{int(W * 0.095)},&H00FFFFFF,&H000000FF,&H00101010,&HC0101010,0,0,0,0,100,100,1,0,3,20,0,8,90,90,{int(H * 0.17)},1",
        f"Style: Credit,{FONT_NAME},{int(W * 0.038)},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,4,0,7,64,64,{int(H * 0.12)},1",
        "", "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for chunk in chunk_words(words):
        texts = [_esc(mask(w["word"]) if profanity_mask else w["word"]).upper() for w in chunk]
        for i, w in enumerate(chunk):
            start = w["start"]
            end = chunk[i + 1]["start"] if i + 1 < len(chunk) else max(w["end"], w["start"] + 0.25)
            if start >= duration:
                break
            parts = [("{\\c&H00E5FF&}" + t + "{\\c&HFFFFFF&}") if j == i else t for j, t in enumerate(texts)]
            lines.append(f"Dialogue: 0,{_ts(start)},{_ts(min(end, duration))},Sub,,0,0,0,,{' '.join(parts)}")
    if hook:
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(min(2.8, duration))},Hook,,0,0,0,,{{\\fad(120,250)}}{_esc(hook).upper()}")
    if credit:
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(duration)},Credit,,0,0,0,,{_esc(credit)}")
    return "\n".join(lines) + "\n"


def piecewise(times: list[float], values: list[float]) -> str:
    """ffmpeg expression: linear interpolation of values over t."""
    vals = [round(v, 1) for v in values]
    if not vals:
        return "0"
    expr = f"{vals[-1]}"
    for i in range(len(times) - 2, -1, -1):
        t0, t1, v0, v1 = times[i], times[i + 1], vals[i], vals[i + 1]
        seg = f"{v0}" if v0 == v1 else f"{v0}+({round(v1 - v0, 1)})*(t-{t0})/{round(t1 - t0, 3)}"
        expr = f"if(lt(t\\,{t1})\\,{seg}\\,{expr})"
    return expr


def render(src: Path, info: dict, win: Window, colE, words_abs: list[dict], work: Path, out_path: Path,
           rcfg: dict, hook: str | None, credit: str | None) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    W, H = int(rcfg.get("width", 1080)), int(rcfg.get("height", 1920))
    sw, sh = info["width"], info["height"]
    dur = round(win.end - win.start, 3)
    fps = min(float(rcfg.get("max_fps", 60)), info["fps"] or 30)
    fps = 60 if fps > 45 else 30

    words = [{"start": round(w["start"] - win.start, 3), "end": round(w["end"] - win.start, 3), "word": w["word"]}
             for w in words_abs if w["end"] > win.start and w["start"] < win.end] if rcfg.get("subtitles", True) else []
    (work / "fonts").mkdir(exist_ok=True)
    for f in FONT_DIR.glob("*.ttf"):
        shutil.copy2(f, work / "fonts" / f.name)
    (work / "subs.ass").write_text(build_ass(words, dur, W, H, hook if rcfg.get("hook_overlay", True) else None,
                                             credit, rcfg.get("mask_profanity", True)), encoding="utf-8")

    layout = rcfg.get("layout", "auto")
    vertical_src = sw / sh <= 0.65
    stats = {}
    if vertical_src:
        layout = "native"
        vf = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black"
    else:
        cw = int(round(sh * W / H / 2) * 2)
        times, xs, stats = crop_track(colE, win.start, win.end, sw, cw)
        if layout == "auto":
            layout = "fit" if stats["too_wide"] else "crop"
        if layout == "crop":
            vf = (f"[0:v]crop=w={cw}:h={sh}:x='{piecewise(times, xs)}':y=0,"
                  f"scale={W}:{H}:flags=lanczos")
        else:
            z = float(rcfg.get("fit_zoom", 1.2))
            fw = int(round(sw / z / 2) * 2)
            fh = int(round(sh / z / 2) * 2)
            ftimes, fxs, _ = crop_track(colE, win.start, win.end, sw, fw)
            vf = (f"[0:v]split=2[a][b];"
                  f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},gblur=sigma=30,"
                  f"eq=brightness=-0.12[bg];"
                  f"[b]crop=w={fw}:h={fh}:x='{piecewise(ftimes, fxs)}':y={(sh - fh) // 2},scale={W}:-2:flags=lanczos[fg];"
                  f"[bg][fg]overlay=(W-w)/2:(H-h)/2-{int(H * 0.07)}")
    vf += f",setsar=1,fps={fps},ass=subs.ass:fontsdir=fonts[v]"
    graph = vf
    if info["has_audio"]:
        lufs = rcfg.get("target_lufs", -14)
        graph += (f";[0:a]loudnorm=I={lufs}:TP=-1.5:LRA=11,aresample=48000,"
                  f"afade=t=in:st=0:d=0.12,afade=t=out:st={max(0, dur - 0.3):.2f}:d=0.3[a]")
    (work / "graph.txt").write_text(graph, encoding="utf-8")

    rel_src = Path(shutil.os.path.relpath(src, work))
    rel_out = Path(shutil.os.path.relpath(out_path, work))
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{win.start:.3f}", "-i", str(rel_src), "-t", f"{dur:.3f}",
           "-filter_complex_script", "graph.txt", "-map", "[v]"]
    if info["has_audio"]:
        cmd += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k", "-ac", "2"]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(rcfg.get("crf", 20)), "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-g", str(fps * 2), "-movflags", "+faststart", str(rel_out)]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    media.run(cmd, cwd=work)
    poster = out_path.with_suffix(".jpg")
    media.extract_frame(out_path, max(0.0, win.peak - win.start), poster, width=540)
    return {"layout": layout, "crop_stats": stats, "fps": fps, "duration": dur, "words": len(words),
            "poster": str(poster)}
