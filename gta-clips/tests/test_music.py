"""The music hold must fire on music and stay quiet on sirens, engines and speech-like noise."""
import unittest

import numpy as np

from clipper.analyze import SR, audio_signals, is_chord


def tone(f, d):
    t = np.arange(int(d * SR)) / SR
    return np.sin(2 * np.pi * f * t)


def game_audio(seconds=30, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(seconds * SR) / SR
    wail = 950 + 420 * np.sin(2 * np.pi * t / 1.6)
    siren = 0.15 * np.sin(2 * np.pi * np.cumsum(wail) / SR)
    phase = np.cumsum(np.full_like(t, 95.0)) / SR
    engine = 0.08 * (np.mod(phase, 1) - 0.5)
    engine = np.convolve(engine, np.ones(10) / 10, mode="same")
    noise = 0.01 * rng.normal(0, 1, len(t))
    x = siren + engine + noise
    for at in (7.3, 19.1):                       # a crash or two: loud, broadband, not periodic
        i = int(at * SR)
        x[i:i + SR // 2] += rng.normal(0, 0.6, SR // 2) * np.exp(-np.arange(SR // 2) / SR / 0.1)
    return x.astype(np.float32)


def music(seconds=30, seed=1):
    rng = np.random.default_rng(seed)
    x = np.zeros(seconds * SR, np.float32)
    beat = 60 / 110
    chords = [(220, 277, 330), (196, 247, 294), (175, 220, 262), (196, 247, 294)]
    k = 0
    while (at := k * beat) < seconds - 3:
        i = int(at * SR)
        hat = rng.normal(0, 1, SR // 20) * np.exp(-np.arange(SR // 20) / SR / 0.01)
        j = i + int(beat / 2 * SR)
        x[j:j + len(hat)] += 0.2 * hat[: max(0, min(len(hat), len(x) - j))]
        if k % 4 == 0:
            ch = sum(tone(f, beat * 4) + 0.4 * tone(2 * f, beat * 4) for f in chords[(k // 4) % 4]) * 0.06
            x[i:i + len(ch)] += ch[: len(x) - i]
        k += 1
    return x


class Music(unittest.TestCase):
    def test_chord_vs_single_harmonic_series(self):
        self.assertFalse(is_chord(np.array([100.0, 200, 300, 400, 500])), "engine harmonics are one source")
        self.assertFalse(is_chord(np.array([950.0, 1900])), "a siren is one tone")
        self.assertTrue(is_chord(np.array([220.0, 277, 330, 440, 554])), "a triad is a chord")

    def test_sirens_and_engine_are_not_music(self):
        a = audio_signals(game_audio(), 30)
        self.assertLess(float(np.percentile(a.music[8:-8], 80)), 0.5)

    def test_music_bed_is_music_even_under_game_audio(self):
        a = audio_signals(game_audio() + music(), 30)
        self.assertGreaterEqual(float(np.percentile(a.music[8:-8], 80)), 0.5)


if __name__ == "__main__":
    unittest.main()
