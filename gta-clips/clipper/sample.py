"""Synthetic test recordings, so the whole pipeline can run before the game is out.

Not GTA footage and not a recreation of it: a top-down toy city drawn with numpy,
stamped SYNTHETIC TEST FOOTAGE, with known events at known times:
   0-30s  calm driving                      (should be ignored)
  30-48s  an NPC dances on the RIGHT edge, runs into the road, gets bumped
          (off-centre action: the 9:16 crop must move right; speech + horn)
  48-70s  calm driving                      (ignored)
  70-112s police chase, near misses, crash at 101s, camera cut at 104s
 112-150s pause menu                        (static: must never be picked)
The --music variant lays a beat + chords over 24-56s (radio left on during the
NPC scene): the NPC clip from it must be HELD for music.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

W, H, FPS, DUR = 1280, 720, 30, 150
SR = 48000
FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"

LINES = [  # (time, voice, text)
    (35.6, "slt", "Hey! Hey you! Nice car!"),
    (41.6, "rms", "Bro, why did he just jump in front of me?"),
    (44.8, "rms", "Ha ha ha. No way."),
    (79.5, "rms", "Go, go, go! They are right behind us!"),
    (102.4, "rms", "No way! Oh my god!"),
    (106.4, "rms", "Okay. That one was my fault."),
]


# ------------------------------------------------------------------ world
def build_map(rng) -> np.ndarray:
    MW, MH = 6000, 2400
    m = np.empty((MH, MW, 3), np.uint8)
    m[:] = (178, 176, 168)                                     # sidewalk
    palette = np.array([(236, 154, 168), (120, 200, 196), (244, 196, 120), (196, 170, 230), (250, 228, 196),
                        (150, 210, 150), (230, 120, 110), (110, 160, 220)], np.uint8)
    for by in range(0, MH, 400):
        for bx in range(0, MW, 500):
            x0, y0, x1, y1 = bx + 104, by + 104, bx + 500 - 14, by + 400 - 14
            cuts = sorted(rng.choice(np.arange(x0 + 80, x1 - 80, 20), size=rng.integers(1, 3), replace=False))
            edges = [x0, *cuts, x1]
            for a, b in zip(edges[:-1], edges[1:]):
                col = palette[rng.integers(len(palette))]
                m[y0:y1, a:b] = col
                m[y0:y0 + 8, a:b] = (col * 0.7).astype(np.uint8)
                m[y0:y1, a:a + 6] = (col * 0.75).astype(np.uint8)
                for _ in range(rng.integers(2, 5)):              # rooftop units
                    ux, uy = rng.integers(a + 12, max(a + 13, b - 40)), rng.integers(y0 + 20, y1 - 40)
                    m[uy:uy + 22, ux:ux + 28] = (col * 0.82).astype(np.uint8)
            for px in range(bx + 110, bx + 490, 70):              # palms on the sidewalk
                cy, cx = by + 97, px
                yy, xx = np.ogrid[-9:10, -9:10]
                disk = xx ** 2 + yy ** 2 <= 81
                m[cy - 9:cy + 10, cx - 9:cx + 10][disk] = (52, 140, 70)
    for ry in range(0, MH, 400):                              # horizontal roads
        m[ry:ry + 90] = (62, 64, 70)
        for x in range(0, MW, 60):
            m[ry + 43:ry + 47, x:x + 30] = (240, 210, 80)
    for rx in range(0, MW, 500):                              # vertical roads
        m[:, rx:rx + 90] = (62, 64, 70)
    return m


def rect(img, x, y, w, h, color):
    x0, y0, x1, y1 = int(max(0, x)), int(max(0, y)), int(min(W, x + w)), int(min(H, y + h))
    if x1 > x0 and y1 > y0:
        img[y0:y1, x0:x1] = color


def car(img, x, y, body, police=False, t=0.0):
    rect(img, x - 33, y - 15, 70, 36, (30, 30, 34))           # shadow
    rect(img, x - 35, y - 18, 70, 36, body)
    rect(img, x + 4, y - 14, 16, 28, (40, 50, 70))            # windshield
    rect(img, x - 26, y - 14, 12, 28, (40, 50, 70))
    if police:
        on = int(t * 8) % 2 == 0
        rect(img, x - 8, y - 16, 8, 32, (255, 40, 40) if on else (70, 20, 20))
        rect(img, x, y - 16, 8, 32, (40, 80, 255) if not on else (20, 30, 80))


def person(img, x, y, shirt):
    rect(img, x - 14, y - 8, 28, 40, shirt)
    rect(img, x - 10, y - 30, 20, 20, (236, 200, 160))
    rect(img, x - 12, y + 32, 9, 16, (40, 40, 60))
    rect(img, x + 3, y + 32, 9, 16, (40, 40, 60))


# ------------------------------------------------------------------ choreography
def player_x(t: float) -> float:
    """Player car world x. Piecewise speeds; calm, stop, calm, chase, crash."""
    segs = [(0, 30, 130), (30, 32.5, 50), (32.5, 48, 0), (48, 70, 120), (70, 101, 640), (101, 150, 0)]
    x = 700.0
    for a, b, v in segs:
        if t <= a:
            break
        x += v * (min(t, b) - a)
    return x


def frame_at(t: float, world: np.ndarray, rng) -> np.ndarray:
    MH, MW, _ = world.shape
    road_y = 800 + 66                                       # lane centre on the road at y=800
    px = player_x(t)
    sway = 0.0
    for c, amp in ((84.0, -70), (93.0, 70)):                # near misses
        if c - 0.6 < t < c + 0.9:
            sway = amp * np.sin(np.pi * (t - c + 0.6) / 1.5)
    py = road_y + sway
    shake = rng.normal(0, 12, 2) if 101.0 <= t < 102.6 else (0, 0)
    zoom = 2 if 104.0 <= t < 112 else 1
    cam_x, cam_y = px - W / (2 * zoom) + shake[0], py - H / (2 * zoom) + 40 + shake[1]
    if zoom == 2:
        cam_x, cam_y = player_x(101) - W / 4 - 120, road_y - H / 4 - 30
    cols = (np.arange(int(W / zoom)) + int(cam_x)) % MW
    rows = np.clip(np.arange(int(H / zoom)) + int(cam_y), 0, MH - 1)
    img = world[rows][:, cols].copy()

    def sx(wx):
        return (wx - cam_x)

    def sy(wy):
        return (wy - cam_y)

    small = np.zeros((int(H / zoom), int(W / zoom), 3), np.uint8)
    del small
    # traffic in the other lane (waits at a red light during the NPC scene, so the
    # NPC is the only thing moving: the crop branch must follow it to the right)
    tt = t if t < 31 else (31 if t < 47 else t - 16)
    for k in range(6):
        ox = (k * 950 + 300 - tt * 260) % 6000
        car(img, sx(ox), sy(road_y - 44), (90 + k * 20, 90, 160 - k * 10))
    if 70 <= t < 101:                                       # oncoming near-miss cars
        for c in (84.0, 93.0):
            if c - 1.2 < t < c + 1.2:
                car(img, W / zoom / 2 + (c - t) * 900, sy(road_y), (240, 240, 240))
    if t >= 101:
        rect(img, sx(player_x(101) + 70), sy(road_y - 30), 150, 70, (90, 70, 50))   # the truck
    # the NPC encounter, right side of the screen
    if 30 <= t < 48:
        nx, ny = player_x(32.5) + 420, road_y - 120
        if t < 38.5:
            ny += -12 * abs(np.sin(t * 7))                   # dancing
            nx += 10 * np.sin(t * 3.5)
        elif t < 40.2:
            k = (t - 38.5) / 1.7
            nx, ny = nx - 360 * k, ny + 110 * k                # runs into the road
        elif t < 42.0:
            k = (t - 40.2) / 1.8
            nx, ny = nx - 360 + 520 * k, ny + 110 - 260 * k + 300 * k * k   # launched
        else:
            nx, ny = nx + 160, ny + 150                         # lies there
        person(img, sx(nx), sy(ny), (255, 120, 20))
    # police
    if 70 <= t:
        for i, back in enumerate((260, 470)):
            lag = min(t, 101.8) if t < 112 else 101.8
            cx = player_x(lag) - back + 30 * np.sin(t * 1.7 + i)
            if t >= 101.8:
                cx = player_x(101) - back + 40
            car(img, sx(cx), sy(road_y + 18 * np.sin(t * 2.3 + i)), (235, 235, 235), police=True, t=t + i * 0.13)
    car(img, sx(px), sy(py), (220, 40, 60))
    if 101.0 <= t < 103.0:                                  # debris
        r2 = np.random.default_rng(int(t * 30))
        for _ in range(14):
            d = (t - 101.0) * 300
            rect(img, sx(player_x(101) + 40) + r2.normal(0, d), sy(road_y) + r2.normal(0, d * 0.6), 7, 7,
                 (200, 200, 200))
    if zoom == 2:
        img = np.repeat(np.repeat(img, 2, axis=0), 2, axis=1)
    if 101.0 <= t < 101.25:                                 # impact flash
        img = (img * 0.3 + 255 * 0.7).astype(np.uint8)
    if t >= 112:                                            # pause menu: dark, static
        img = (img * 0.25).astype(np.uint8)
        for i in range(6):
            rect(img, 80, 160 + i * 70, 340, 48, (70, 70, 80) if i else (220, 180, 60))
    return img


# ------------------------------------------------------------------ audio
def tone(f, d, sr=SR):
    t = np.arange(int(d * sr)) / sr
    return np.sin(2 * np.pi * f * t)


def make_audio(music: bool, speech_dir: Path) -> np.ndarray:
    rng = np.random.default_rng(7)
    n = DUR * SR
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    white = rng.normal(0, 1, n).astype(np.float32)
    pink = np.cumsum(white) * 0.002
    pink -= np.convolve(pink, np.ones(4800) / 4800, mode="same")
    out += 0.03 * pink
    speed = np.interp(t, [0, 30, 32.5, 48, 50, 70, 72, 101, 101.1, 150], [130, 130, 0, 0, 120, 120, 640, 640, 0, 0])
    f = 38 + speed / 10
    phase = 2 * np.pi * np.cumsum(f) / SR
    engine = (np.mod(phase / (2 * np.pi), 1) - 0.5) * (0.05 + speed / 6000)
    engine = np.convolve(engine, np.ones(40) / 40, mode="same")
    out += engine * (t < 112)

    def add(sig, at, gain=1.0):
        i = int(at * SR)
        j = min(n, i + len(sig))
        out[i:j] += gain * sig[: j - i]

    add((np.sign(tone(392, 0.6)) + np.sign(tone(494, 0.6))) * 0.5, 40.0, 0.22)                      # horn
    add(tone(55, 0.3) * np.exp(-np.arange(int(0.3 * SR)) / SR / 0.08), 40.2, 0.6)                   # thump
    st = (t >= 70) & (t < 112)
    wail = 950 + 420 * np.sin(2 * np.pi * t / 1.6)
    out += st * 0.12 * np.sin(2 * np.pi * np.cumsum(wail) / SR)
    for c in (84.0, 93.0):                                                                          # tyre squeal
        sq = rng.normal(0, 1, int(0.7 * SR))
        sq = sq - np.convolve(sq, np.ones(12) / 12, mode="same")
        add(sq * np.hanning(len(sq)), c - 0.2, 0.25)
    dec = np.exp(-np.arange(int(1.6 * SR)) / SR / 0.35)
    crash = rng.normal(0, 1, len(dec)) * dec * 0.8 + tone(48, 1.6) * dec * 0.5
    for fq in (810, 1270, 1930):
        crash += tone(fq, 1.6) * dec * 0.12
    add(crash, 101.0)
    out += (t >= 112) * 0.006 * tone(110, DUR)[:n]

    if music:                                                                                       # licensed-radio stand-in
        beat = 60 / 110
        chords = [(220, 277, 330), (196, 247, 294), (175, 220, 262), (196, 247, 294)]
        for k in range(int((56 - 24) / beat)):
            at = 24 + k * beat
            kick = tone(60, 0.25) * np.exp(-np.arange(int(0.25 * SR)) / SR / 0.05)
            add(kick, at, 0.45)
            hat = rng.normal(0, 1, int(0.05 * SR)) * np.exp(-np.arange(int(0.05 * SR)) / SR / 0.01)
            add(hat, at + beat / 2, 0.18)
            if k % 4 == 0:
                ch = sum(tone(fq, beat * 4) + 0.4 * tone(fq * 2, beat * 4) for fq in chords[(k // 4) % 4])
                add(ch * np.minimum(1, np.arange(len(ch)) / 2000) * 0.06, at)

    for at, voice, text in LINES:
        txt = speech_dir / f"line_{at}.txt"
        wav = speech_dir / f"line_{at}.wav"
        txt.write_text(text)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"flite=textfile={txt.name}:voice={voice}",
                        "-ar", str(SR), "-ac", "1", wav.name], cwd=speech_dir, check=True)
        with wave.open(str(wav)) as w:
            s = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        add(s / (np.abs(s).max() + 1e-6), at, 0.55)
    peak = np.abs(out).max()
    return (out / peak * 0.9 if peak > 0.9 else out).astype(np.float32)


def write_wav(path: Path, mono: np.ndarray) -> None:
    pcm = (np.clip(mono, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


# ------------------------------------------------------------------ main
def make_samples(cfg, music: bool = False) -> list[Path]:
    dest = cfg.path(cfg["intake"].get("inbox", "inbox")) / "sample"
    dest.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(42)
    world = build_map(rng)
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        shutil.copy2(FONT_DIR / "Anton-Regular.ttf", d / "font.ttf")
        video = d / "video.mp4"
        enc = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
             "-i", "-", "-vf", "drawtext=fontfile=font.ttf:text='SYNTHETIC TEST FOOTAGE':x=24:y=20:fontsize=30:"
             "fontcolor=white@0.85:box=1:boxcolor=black@0.45:boxborderw=8",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", video.name],
            stdin=subprocess.PIPE, cwd=d)
        frng = np.random.default_rng(1)
        for i in range(DUR * FPS):
            enc.stdin.write(frame_at(i / FPS, world, frng).tobytes())
        enc.stdin.close()
        if enc.wait() != 0:
            raise RuntimeError("sample video encode failed")
        outs = []
        for variant in ([False, True] if music else [False]):
            wav = d / f"audio_{int(variant)}.wav"
            write_wav(wav, make_audio(variant, d))
            name = "sample_music.mp4" if variant else "sample_chase.mp4"
            out = dest / name
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video), "-i", str(wav), "-c:v", "copy",
                            "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-shortest",
                            "-metadata", "creation_time=2026-11-20T18:00:00Z", str(out)], check=True)
            outs.append(out)
    return outs
