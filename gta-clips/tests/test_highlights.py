"""The window rules: what gets picked, how long, with how much setup."""
import unittest

import numpy as np

from clipper.analyze import BIN
from clipper.highlights import blend, pick

CFG = {"min_seconds": 15, "max_seconds": 40, "setup_seconds": 9, "min_setup_seconds": 5, "payoff_seconds": 4,
       "max_clips_per_recording": 3, "min_peak_score": 1.5, "min_gap_seconds": 20}
W = {"motion": 0.3, "audio_onset": 0.25, "loudness": 0.15, "scene_cut": 0.1, "speech": 0.2}


def timeline(seconds, events=(), seed=0):
    """Noisy baseline with optional (time, strength) events in motion + audio."""
    n = int(seconds / BIN)
    rng = np.random.default_rng(seed)
    motion = 15 + rng.normal(0, 2, n)
    onset = np.abs(rng.normal(0, 0.3, n))
    loud = -40 + rng.normal(0, 1, n)
    for t, k in events:
        b = int(t / BIN)
        motion[b:b + 2] += 30 * k
        onset[b] += 15 * k
        loud[b:b + 3] += 10 * k
    z = np.zeros(n)
    return motion, onset, loud, z, z, np.zeros(n, bool), np.zeros(n, bool)


def run(seconds, events=(), speech=(), dead=None):
    m, o, l, c, ex, mask, d = timeline(seconds, events)
    if dead is not None:
        d = dead
    s = blend(m, o, l, c, ex, mask, d, W)
    from clipper.highlights import robust_z
    return pick(s, seconds, CFG, list(speech), [], robust_z(m), d)


class Picking(unittest.TestCase):
    def test_pure_noise_gives_nothing(self):
        for seed in range(5):
            m, o, l, c, ex, mask, d = timeline(1800, seed=seed)
            s = blend(m, o, l, c, ex, mask, d, W)
            from clipper.highlights import robust_z
            wins, skipped = pick(s, 1800, CFG, [], [], robust_z(m), d)
            self.assertEqual(wins, [], f"noise produced a clip (seed {seed})")
            self.assertEqual(skipped[-1]["reason"], "weak")

    def test_event_gets_setup_and_length_rules(self):
        wins, _ = run(300, [(150, 1.0)])
        self.assertEqual(len(wins), 1)
        w = wins[0]
        self.assertTrue(w.start <= 150 <= w.end)
        self.assertGreaterEqual(w.peak - w.start, CFG["min_setup_seconds"], "payoff needs setup before it")
        self.assertTrue(15 <= w.length <= 40, w.length)

    def test_event_at_start_still_meets_min_length(self):
        wins, _ = run(300, [(3, 1.0)])
        self.assertEqual(len(wins), 1)
        self.assertEqual(wins[0].start, 0)
        self.assertGreaterEqual(wins[0].length, 15)

    def test_close_events_make_one_clip(self):
        wins, _ = run(300, [(100, 1.0), (108, 0.9)])
        self.assertEqual(len(wins), 1)

    def test_far_events_make_two_clips_best_first_limit(self):
        wins, _ = run(600, [(100, 1.0), (400, 1.0)])
        self.assertEqual(len(wins), 2)

    def test_never_starts_mid_sentence(self):
        line = {"start": 138.0, "end": 141.5, "text": "wait wait look at this", "words": []}
        wins, _ = run(300, [(150, 1.0)], speech=[line])
        self.assertFalse(line["start"] < wins[0].start < line["end"], "clip opens mid-sentence")

    def test_dead_screen_never_wins(self):
        n = int(300 / BIN)
        dead = np.zeros(n, bool)
        dead[int(140 / BIN):int(170 / BIN)] = True       # pause menu where the spike is
        wins, _ = run(300, [(150, 1.0)], dead=dead)
        self.assertEqual(wins, [])


if __name__ == "__main__":
    unittest.main()
