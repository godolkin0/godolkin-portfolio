"""classify, part 2: blend the signals into one score and cut windows around peaks.

Pure functions over arrays, so the rules can be tested without any video.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .analyze import BIN, VFPS


@dataclass
class Window:
    start: float
    end: float
    peak: float
    score: float
    category: str
    facts: dict = field(default_factory=dict)

    @property
    def length(self) -> float:
        return self.end - self.start


def robust_z(x: np.ndarray) -> np.ndarray:
    if len(x) == 0:
        return x
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826
    scale = mad if mad > 1e-6 else (np.std(x) if np.std(x) > 1e-6 else 1.0)
    return np.clip((x - med) / scale, -1.0, 4.0)


def to_bins(frame_values: np.ndarray, nbins: int, reducer=np.max) -> np.ndarray:
    per = int(BIN * VFPS)
    out = np.zeros(nbins, np.float32)
    for b in range(nbins):
        seg = frame_values[b * per:(b + 1) * per]
        out[b] = reducer(seg) if len(seg) else 0.0
    return out


def rolling_median(x: np.ndarray, half: int) -> np.ndarray:
    return np.array([np.median(x[max(0, i - half):i + half + 1]) for i in range(len(x))], np.float32)


def motion_spike(motion: np.ndarray) -> np.ndarray:
    """Motion compared with the surrounding 16 s, so a crash in the middle of a
    chase still stands out even though the whole chase is busy."""
    base = rolling_median(motion, int(8 / BIN))
    scale = np.median(np.abs(motion - np.median(motion))) * 1.4826 or (np.std(motion) or 1.0)
    return np.clip((motion - base) / scale, 0, 4)


def blend(motion, onset, loud, cut, speech_excite, speech_mask, dead, weights: dict) -> np.ndarray:
    z_speech = np.where(speech_mask, np.clip(speech_excite / 1.5, 0, 4), 0)
    wm = weights.get("motion", 0.3)
    s = (wm * 0.5 * robust_z(motion) + wm * 0.8 * motion_spike(motion)
         + weights.get("audio_onset", 0.25) * robust_z(onset)
         + weights.get("loudness", 0.15) * robust_z(loud)
         + weights.get("scene_cut", 0.1) * np.clip(cut / 0.25, 0, 4)
         + weights.get("speech", 0.2) * z_speech)
    # Light smoothing keeps a half-second crash visible; a rolling max over 1.5 s
    # lets a moment's neighbours share its peak so the window centres sensibly.
    s = np.convolve(s, [0.25, 0.5, 0.25], mode="same")
    s = np.maximum(s, 0.85 * np.array([s[max(0, i - 1):i + 2].max() for i in range(len(s))]))
    s[dead] = np.minimum(s[dead], 0)                      # menus, pauses, black screens never win
    return s.astype(np.float32)


def _snap_start(t: float, peak: float, speech: list[dict], cuts: list[float], min_setup: float) -> float:
    # never start mid-sentence: back up to the sentence start if it is close
    for s in speech:
        if s["start"] < t < s["end"] and t - s["start"] <= 4:
            return s["start"]
    # otherwise start on a nearby hard cut so the clip opens clean
    near = [c for c in cuts if abs(c - t) <= 2 and peak - c >= min_setup]
    return min(near, key=lambda c: abs(c - t)) if near else t


def _extend_end(t: float, speech: list[dict], limit: float) -> float:
    # never stop mid-sentence: finish the line if it ends soon enough
    for s in speech:
        if s["start"] < t < s["end"] and s["end"] - t <= 5:
            return min(limit, s["end"] + 0.4)
    return t


def pick(score: np.ndarray, duration: float, cfg: dict, speech: list[dict], cuts: list[float],
         motion_z: np.ndarray, dead: np.ndarray) -> tuple[list[Window], list[dict]]:
    """Returns (windows, skipped). skipped explains every rejected candidate."""
    mn, mx = float(cfg.get("min_seconds", 15)), float(cfg.get("max_seconds", 40))
    setup, min_setup = float(cfg.get("setup_seconds", 9)), float(cfg.get("min_setup_seconds", 5))
    payoff = float(cfg.get("payoff_seconds", 4))
    thresh = float(cfg.get("min_peak_score", 1.5))
    gap = float(cfg.get("min_gap_seconds", 20))
    max_clips = int(cfg.get("max_clips_per_recording", 3))

    out: list[Window] = []
    skipped: list[dict] = []
    if duration < mn:
        return out, [{"reason": "recording_too_short", "duration": round(duration, 1)}]
    s = score.copy()
    n = len(s)
    while len(out) < max_clips and n:
        b = int(np.argmax(s))
        peak_val = float(s[b])
        if not np.isfinite(peak_val):
            break
        if peak_val < thresh:
            skipped.append({"reason": "weak", "best_remaining_score": round(peak_val, 2), "threshold": thresh,
                            "at": round(b * BIN, 1)})
            break
        peak = b * BIN + BIN / 2
        # the event: contiguous stretch around the peak above half its height
        a = b
        while a > 0 and s[a - 1] > peak_val * 0.5:
            a -= 1
        z = b
        while z < n - 1 and s[z + 1] > peak_val * 0.5:
            z += 1
        ev_start, ev_end = a * BIN, (z + 1) * BIN
        start = max(0.0, min(ev_start, peak - min_setup) - setup)
        start = max(0.0, min(start, peak - min_setup))
        start = _snap_start(start, peak, speech, cuts, min_setup)
        end = min(duration, max(ev_end, peak) + payoff)
        end = _extend_end(end, speech, duration)
        # fit the length rules: grow setup first (context), then payoff
        if end - start < mn:
            need = mn - (end - start)
            grow_back = min(need, start)
            start -= grow_back
            end = min(duration, end + (need - grow_back))
        if end - start > mx:
            start = max(start, min(peak - min_setup, end - mx))
            end = min(end, start + mx)
        length = end - start
        b0, b1 = int(start / BIN), max(int(start / BIN) + 1, int(end / BIN))
        if length < mn - 0.01:
            skipped.append({"reason": "cannot_fit_min_length", "at": round(peak, 1)})
        elif float(dead[b0:b1].mean()) > 0.35:
            skipped.append({"reason": "mostly_static_or_black", "at": round(peak, 1)})
        elif any(not (end <= w.start - gap or start >= w.end + gap) for w in out):
            skipped.append({"reason": "overlaps_better_clip", "at": round(peak, 1)})
        else:
            sustained = float((motion_z[b0:b1] > 1.0).mean())
            has_speech = any(sp["end"] > start and sp["start"] < end for sp in speech)
            category = "chase" if sustained >= 0.45 and length >= 15 else ("talk" if has_speech else "moment")
            out.append(Window(start=round(start, 2), end=round(end, 2), peak=round(peak, 2),
                              score=round(peak_val, 2), category=category,
                              facts={"event": [round(ev_start, 1), round(ev_end, 1)],
                                     "sustained_motion": round(sustained, 2)}))
        lo, hi = max(0, int((start - gap) / BIN)), min(n, int((end + gap) / BIN) + 1)
        s[lo:hi] = -np.inf
    return sorted(out, key=lambda w: w.start), skipped


def crop_track(colE: np.ndarray, start: float, end: float, src_w: int, crop_w: int,
               step: float = 0.5) -> tuple[list[float], list[float], dict]:
    """Horizontal crop position over time, following residual motion.
    Returns (times, x_pixels, stats): stats["inside"] is how much of the window's
    motion energy the crop keeps on screen; stats["too_wide"] says crop is unsafe."""
    f0, f1 = int(start * VFPS), max(int(start * VFPS) + 1, int(end * VFPS))
    E = colE[f0:f1]
    W = E.shape[1] if E.size else 160
    xs = (np.arange(W) + 0.5) / W
    half = crop_w / src_w / 2
    crop_share = 2 * half
    cw = max(1, int(round(crop_share * W)))
    centers, kinds = [], []
    for row in E:
        tot = row.sum()
        if tot < 0.5 * W * 0.05:             # nothing moving: drift back to centre
            centers.append(np.nan)
            kinds.append("still")
            continue
        win_best = np.convolve(row, np.ones(cw), mode="valid")
        best_share = win_best.max() / tot
        if best_share < crop_share * 1.5:    # motion everywhere = camera pan: centre is right
            centers.append(np.nan)
            kinds.append("pan")
            continue
        # concentrated: aim at the densest crop-sized region, not the mean of everything
        k = int(np.argmax(win_best))
        centers.append((k + cw / 2) / W)
        kinds.append("focus" if best_share >= 0.7 else "split")
    # Targets: follow what is happening; on a still frame HOLD the last subject
    # (someone lying on the road is still the subject); on camera pan, centre.
    target = np.full(len(centers), np.nan)
    last = None
    for i, (kind, c) in enumerate(zip(kinds, centers)):
        if kind in ("focus", "split"):
            last = c
            target[i] = c
        elif kind == "still" and last is not None:
            target[i] = last
        elif kind == "pan":
            target[i] = 0.5
    # a still stretch before any subject takes the first subject's position
    idx = np.nonzero(~np.isnan(target))[0]
    target = np.interp(np.arange(len(target)), idx, target[idx]) if len(idx) else np.full(len(target), 0.5)
    # Zero-lag smoothing: the clip is processed after the fact, so smooth forwards
    # AND backwards; the camera arrives with the action instead of after it.
    def ema(x, a):
        y = np.empty_like(x)
        acc = x[0] if len(x) else 0.5
        for i, v in enumerate(x):
            acc += a * (v - acc)
            y[i] = acc
        return y
    smooth = (ema(target, 0.3) + ema(target[::-1], 0.3)[::-1]) / 2 if len(target) else target
    max_step = 0.3 / VFPS                     # never faster than 30% of frame width per second
    for i in range(1, len(smooth)):
        smooth[i] = smooth[i - 1] + np.clip(smooth[i] - smooth[i - 1], -max_step, max_step)
    smooth = np.clip(smooth, half, 1 - half)
    inside, missed = [], 0
    for row, c, kind in zip(E, smooth, kinds):
        tot = row.sum()
        if kind in ("still", "pan") or tot <= 0:
            continue
        lo, hi = int((c - half) * W), int(np.ceil((c + half) * W))
        share = row[max(0, lo):min(W, hi)].sum() / tot
        inside.append(share)
        if kind == "split" or share < 0.5:
            missed += 1
    active = sum(k in ("focus", "split") for k in kinds)
    inside_frac = float(np.mean(inside)) if inside else 1.0
    # Too wide to crop = in over a third of the frames where something specific is
    # happening, the crop would lose most of it (two things far apart, or action
    # moving faster than a smooth camera can follow). Then show the whole frame.
    too_wide = active > 0 and missed / active > 0.35
    best_frac = float(np.mean([k == "focus" for k in kinds])) if kinds else 0.0
    times, xs_px = [], []
    t = 0.0
    while t <= (end - start) + 1e-6:
        i = min(len(smooth) - 1, int(t * VFPS)) if len(smooth) else 0
        c = smooth[i] if len(smooth) else 0.5
        times.append(round(t, 3))
        xs_px.append(float(np.clip(c * src_w - crop_w / 2, 0, src_w - crop_w)))
        t += step
    return times, xs_px, {"inside": round(inside_frac, 2), "focus_frames": round(best_frac, 2),
                          "kinds": {k: kinds.count(k) for k in set(kinds)}, "too_wide": too_wide}
