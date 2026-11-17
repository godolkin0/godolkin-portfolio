"""classify, part 1: turn a recording into per-moment signals.

Signals, all on one timeline of BIN-second steps:
  motion      how much the picture changes (chases, crashes, ragdolls)
  scene_cut   hard cuts / camera switches
  loudness    sound level in dB
  audio_onset sudden sound events (crash, gunshot, horn, scream) vs the local norm
  speech      excitement in what is said (when anyone speaks)
  static      paused / menu / frozen frames (never a highlight)
  letterbox   cinematic bars (cutscenes, spoiler risk)
  music       heuristic likelihood of music (licensed radio risk)
plus, per video frame, where the action is horizontally (for the 9:16 crop).
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

BIN = 0.5            # seconds per timeline bin
VFPS = 4             # analysis frame rate
VW, VH = 160, 90     # analysis frame size
SR = 16000           # analysis audio rate


@dataclass
class VideoSignals:
    t: np.ndarray            # frame times (s)
    motion: np.ndarray
    cut: np.ndarray
    luma: np.ndarray
    letterbox: np.ndarray    # bool
    colE: np.ndarray         # (frames, VW) motion energy per column, camera pan removed
    dhash: list[int] = field(default_factory=list)  # one 64-bit hash per second


@dataclass
class AudioSignals:
    t: np.ndarray            # bin times
    loud_db: np.ndarray
    onset: np.ndarray
    music: np.ndarray        # 0..1 per bin
    pcm: np.ndarray | None = None   # float32 mono 16 kHz, kept for speech


@dataclass
class Speech:
    segments: list[dict]     # {start, end, text, words:[{start,end,word}]}
    music_hint: list[tuple[float, float]] = field(default_factory=list)


# ---------------------------------------------------------------- video
def video_signals(path: Path) -> VideoSignals:
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf",
           f"fps={VFPS},scale={VW}:{VH}:flags=area,format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    size = VW * VH
    motion, cut, luma, letter, cols, hashes = [], [], [], [], [], []
    prev = prev_hist = None
    i = 0
    band = max(2, int(VH * 0.11))
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        f = np.frombuffer(buf, dtype=np.uint8).reshape(VH, VW).astype(np.int16)
        hist = np.bincount((f >> 3).ravel(), minlength=32) / size
        if prev is None:
            m, c, ce = 0.0, 0.0, np.zeros(VW, np.float32)
        else:
            d = np.abs(f - prev).astype(np.float32)
            m = float(d.mean())
            c = float(0.5 * np.abs(hist - prev_hist).sum())
            col = d.mean(axis=0)
            ce = np.clip(col - np.median(col), 0, None)   # remove uniform camera pan
        top, bot, mid = f[:band].mean(), f[-band:].mean(), f[band:-band].mean()
        top_sd, bot_sd = f[:band].std(), f[-band:].std()
        letter.append(bool(top < 14 and bot < 14 and top_sd < 6 and bot_sd < 6 and mid > 28))
        motion.append(m); cut.append(c); luma.append(float(f.mean())); cols.append(ce)
        if i % VFPS == 0:
            hashes.append(_dhash(f))
        prev, prev_hist = f, hist
        i += 1
    proc.stdout.close()
    proc.wait()
    n = len(motion)
    return VideoSignals(
        t=np.arange(n) / VFPS, motion=np.array(motion, np.float32), cut=np.array(cut, np.float32),
        luma=np.array(luma, np.float32), letterbox=np.array(letter, bool),
        colE=np.array(cols, np.float32).reshape(n, VW) if n else np.zeros((0, VW), np.float32), dhash=hashes)


def _dhash(f: np.ndarray) -> int:
    h, w = f.shape
    small = f[: h - h % 8, : w - w % 9].reshape(8, (h - h % 8) // 8, 9, (w - w % 9) // 9).mean(axis=(1, 3))
    bits = (small[:, 1:] > small[:, :-1]).ravel()
    return int("".join("1" if b else "0" for b in bits), 2)


# ---------------------------------------------------------------- audio
def read_pcm(path: Path) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    raw = subprocess.run(cmd, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def audio_signals(pcm: np.ndarray, duration: float) -> AudioSignals:
    nbins = max(1, int(np.ceil(duration / BIN)))
    hop = int(BIN * SR)
    loud = np.full(nbins, -90.0, np.float32)
    for b in range(nbins):
        seg = pcm[b * hop:(b + 1) * hop]
        if len(seg):
            loud[b] = 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-6)

    # Spectral analysis in chunks so an hour of audio never sits in memory as a spectrogram.
    n_fft, step = 1024, 512                       # 32 ms hop
    win = np.hanning(n_fft).astype(np.float32)
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    tonal_band = (freqs > 200) & (freqs < 4000)
    band_freqs = freqs[tonal_band]
    hi_band = freqs > 3000          # drums live up here; engines and sirens mostly do not
    flux_all, perc_all, poly_all = [], [], []
    prev_mag = None
    prev_peaks = None
    persist = np.zeros(int(tonal_band.sum()), np.int16)
    chunk = SR * 30
    for c0 in range(0, len(pcm), chunk):
        x = pcm[max(0, c0 - n_fft):c0 + chunk]
        if len(x) < n_fft:
            break
        frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::step] * win
        mag = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
        logm = np.log1p(mag * 50)
        for row, lrow in zip(mag, logm):
            if prev_mag is not None:
                diff = np.clip(lrow - prev_mag, 0, None)
                flux_all.append(float(diff.sum()))
                perc_all.append(float((diff[hi_band] > 0.6).mean()))   # high-band hits = percussive
            else:
                flux_all.append(0.0); perc_all.append(0.0)
            prev_mag = lrow
            # tonal peaks that persist frame to frame (sustained notes)
            band = lrow[tonal_band]
            smooth = np.convolve(band, np.ones(17) / 17, mode="same")
            peaks = (band > smooth + 0.9) & (band > np.roll(band, 1)) & (band >= np.roll(band, -1))
            if prev_peaks is not None:
                near = peaks & (prev_peaks | np.roll(prev_peaks, 1) | np.roll(prev_peaks, -1))
                persist = np.where(near, persist + 1, 0).astype(np.int16)
            prev_peaks = peaks
            poly_all.append(1.0 if is_chord(band_freqs[persist >= 5]) else 0.0)
    fps_spec = SR / step
    flux = np.array(flux_all, np.float32)
    perc = np.array(perc_all, np.float32)
    poly = np.array(poly_all, np.float32)

    onset = np.zeros(nbins, np.float32)
    music = np.zeros(nbins, np.float32)
    per_bin = int(round(BIN * fps_spec))
    if len(flux):
        fb = np.array([flux[b * per_bin:(b + 1) * per_bin].max(initial=0) for b in range(nbins)], np.float32)
        # sudden events relative to the surrounding 6 seconds
        k = int(6 / BIN)
        med = np.array([np.median(fb[max(0, b - k):b + k + 1]) for b in range(nbins)], np.float32)
        onset = np.clip((fb - med) / (med + 1e-3), 0, None)
        # A sudden jump in level counts on its own: a crash over music or sirens
        # adds little spectral contrast but is still +10 dB in half a second.
        jump = np.concatenate([[0], np.diff(loud)])
        onset = onset + np.clip(jump - 3, 0, 20) / 2
        music = _music_likelihood(perc, poly, fps_spec, nbins)
    t = np.arange(nbins) * BIN
    return AudioSignals(t=t, loud_db=loud, onset=onset, music=music, pcm=pcm)


def is_chord(f: np.ndarray) -> bool:
    """True when sustained notes belong to MORE than one harmonic series.
    An engine or a voice is one series (all peaks are multiples of one pitch);
    a siren is one gliding tone; a chord is several pitches at once."""
    if len(f) < 3:
        return False
    merged = [f[0]]
    for x in f[1:]:
        if x - merged[-1] > 35:
            merged.append(x)
    F = np.array(merged)
    if len(F) < 3:
        return False
    # Candidate pitches come from the spacing between partials (an engine whose
    # fundamental sits below the band still shows its spacing), never from F/2 or
    # F/3: a major triad lines up with the series of a note an octave below.
    gaps = np.diff(F)
    best = 0
    for f0 in {F[0], float(gaps.min()), float(np.median(gaps))}:
        if f0 < 50:
            continue
        k = np.round(F / f0)
        best = max(best, int(np.sum((k >= 1) & (np.abs(F - k * f0) <= 0.035 * F))))
    return len(F) - best >= 2


def _beat_regularity(perc: np.ndarray, fps_spec: float) -> float:
    """Regular broadband hits (drums) at 0.25-1.0 s intervals. Gunfire is faster,
    footsteps are quieter, speech is irregular, a crash happens once."""
    # Hits are judged against the strongest hits nearby, so weak noise blips under
    # sirens and engines do not count as drums and break the rhythm.
    floor = max(0.22, 0.5 * float(np.percentile(perc, 99))) if len(perc) else 1.0
    on = np.nonzero((perc[1:-1] > floor) & (perc[1:-1] >= perc[:-2]) & (perc[1:-1] > perc[2:]))[0] + 1
    if len(on) < 6:
        return 0.0
    keep = [on[0]]
    for i in on[1:]:
        if i - keep[-1] >= 0.1 * fps_spec:
            keep.append(i)
    t = np.array(keep) / fps_spec
    ioi = np.diff(t)
    cand = ioi[(ioi >= 0.25) & (ioi <= 1.0)]
    if len(cand) < 4:
        return 0.0
    best = 0.0
    for p in cand:
        k = np.round(ioi / p)
        fit = np.mean((k >= 1) & (k <= 2) & (np.abs(ioi - k * p) <= 0.04))
        best = max(best, float(fit))
    rate = len(t) / max(1.0, (t[-1] - t[0]))
    return float(np.clip((best - 0.45) / 0.35, 0, 1) * np.clip((rate - 0.8) / 0.8, 0, 1))


def _music_likelihood(perc: np.ndarray, poly: np.ndarray, fps_spec: float, nbins: int) -> np.ndarray:
    """Heuristic, deliberately conservative: music = chords AND a regular beat.
    Either one alone stays under the default 0.5 hold threshold, so a siren, an
    engine or running footsteps do not trip it. Holds for review, never deletes."""
    out = np.zeros(nbins, np.float32)
    w = int(8 * fps_spec)
    per_bin = BIN * fps_spec
    for b in range(nbins):
        c = int(b * per_bin)
        lo, hi = max(0, c - w // 2), min(len(perc), c + w // 2)
        if hi - lo < w // 2:
            continue
        beat = _beat_regularity(perc[lo:hi], fps_spec)
        chords = float(np.clip((np.mean(poly[lo:hi]) - 0.08) / 0.35, 0, 1))
        both = 0.1 if beat > 0.5 and chords > 0.5 else 0.0
        out[b] = 0.45 * beat + 0.45 * chords + both
    return out


# ---------------------------------------------------------------- speech
EXCITED = re.compile(
    r"\b(no way|what|wait|bro|bruh|yo|oh my god|omg|run|go go|hell|holy|dude|why|look|haha+|lol|lmao|"
    r"oh no|get out|watch out|are you serious|nah)\b", re.I)
HALLUCINATIONS = ("thank you for watching", "subtitles by", "please subscribe", "thanks for watching")
_MODELS: dict = {}


def transcribe(pcm: np.ndarray, model_name: str, language: str, log) -> Speech:
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        log("classify", "speech_absent", "faster-whisper not installed: no speech signal, no subtitles", level="warn")
        return Speech(segments=[])
    model = _MODELS.get(model_name)
    if model is None:
        model = _MODELS[model_name] = WhisperModel(model_name, device="cpu", compute_type="int8")
    segs, _info = model.transcribe(pcm, language=language or None, vad_filter=True, word_timestamps=True,
                                   condition_on_previous_text=False, beam_size=5)
    out, music = [], []
    for s in segs:
        text = (s.text or "").strip()
        if "♪" in text or "[music" in text.lower():
            music.append((s.start, s.end))
            continue
        if not text or s.no_speech_prob > 0.6 and s.avg_logprob < -1.0:
            continue
        if any(h in text.lower() for h in HALLUCINATIONS):
            continue
        words = [{"start": float(w.start), "end": float(w.end), "word": w.word.strip()} for w in (s.words or []) if w.word.strip()]
        out.append({"start": float(s.start), "end": float(s.end), "text": text, "words": words})
    return Speech(segments=out, music_hint=music)


def lines(speech: Speech, pause: float = 0.6) -> list[dict]:
    """Re-cut the transcript into short lines from WORD timings. Whisper segments
    can run 40 s across a siren; a line ends at . ! ? or a real pause."""
    out: list[dict] = []
    cur: list[dict] = []
    words = [w for s in speech.segments for w in s["words"]]
    for w in words:
        if cur and w["start"] - cur[-1]["end"] > pause:
            out.append(cur)
            cur = []
        cur.append(w)
        if w["word"].endswith((".", "!", "?")):
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return [{"start": c[0]["start"], "end": c[-1]["end"], "text": " ".join(x["word"] for x in c), "words": c}
            for c in out]


def speech_signal(speech: Speech, nbins: int, loud_db: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Per-bin speech excitement from word timings, not segment boundaries."""
    excite = np.zeros(nbins, np.float32)
    mask = np.zeros(nbins, bool)
    base = float(np.median(loud_db)) if len(loud_db) else -60
    for ln in lines(speech):
        b0, b1 = int(ln["start"] / BIN), min(nbins, int(np.ceil(ln["end"] / BIN)) + 1)
        if b0 >= nbins:
            continue
        mask[b0:b1] = True
        hits = len(EXCITED.findall(ln["text"]))
        bangs = ln["text"].count("!") + ln["text"].count("?")
        rate = len(ln["words"]) / max(0.5, ln["end"] - ln["start"])
        shout = max(0.0, float(loud_db[b0:b1].mean()) - base) / 6 if b1 > b0 else 0
        val = hits * 1.0 + bangs * 0.4 + max(0, rate - 2.5) * 0.4 + shout
        excite[b0:b1] = np.maximum(excite[b0:b1], val)
    return excite, mask
