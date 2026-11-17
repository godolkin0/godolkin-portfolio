"""Whole pipeline on the synthetic samples. Slow (~1-3 min), so opt-in:

    CLIPPER_E2E=1 python -m unittest tests.test_e2e

Uses inbox/sample/*.mp4 if present (python -m clipper sample --music), else generates them.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,width,height",
                          "-show_entries", "format=duration", "-of", "json", str(path)], capture_output=True).stdout
    return json.loads(out)


@unittest.skipUnless(os.environ.get("CLIPPER_E2E") == "1", "set CLIPPER_E2E=1 to run the slow end-to-end test")
class EndToEnd(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from clipper import config, sample
        src = ROOT / "inbox" / "sample"
        cls.samples = {p.name: p for p in src.glob("*.mp4")} if src.exists() else {}
        if not {"sample_chase.mp4", "sample_music.mp4"} <= set(cls.samples):
            cls.gen = tempfile.TemporaryDirectory()
            g = Path(cls.gen.name)
            for f in ("config.toml", "sources.toml"):
                shutil.copy2(ROOT / f, g / f)
            cls.samples = {p.name: p for p in sample.make_samples(config.load(g), music=True)}

    def run_root(self, files):
        from clipper import config, pipeline
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for f in ("config.toml", "sources.toml"):
            shutil.copy2(ROOT / f, root / f)
        (root / "inbox" / "sample").mkdir(parents=True)
        for name in files:
            shutil.copy2(self.samples[name], root / "inbox" / "sample" / name)
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "BUFFER_API_KEY": ""}):
            cfg = config.load(root)
            summary = pipeline.run_once(cfg, ignore_stability=True)
        db = sqlite3.connect(root / "state" / "clips.db")
        db.row_factory = sqlite3.Row
        return root, summary, db.execute("SELECT * FROM clips ORDER BY start").fetchall()

    def test_chase_sample(self):
        root, summary, clips = self.run_root(["sample_chase.mp4"])
        self.assertTrue(summary["ok"], summary)
        self.assertEqual(len(clips), 2, [dict(c) for c in clips])
        npc, chase = clips
        self.assertTrue(npc["start"] <= 40.2 <= npc["end"], "NPC clip must contain the bump")
        self.assertTrue(chase["start"] <= 101 <= chase["end"], "chase clip must contain the crash")
        self.assertGreaterEqual(101 - chase["start"], 5, "crash needs setup before it")
        self.assertEqual(npc["layout"], "crop", "single off-centre subject: tracking crop")
        self.assertEqual(chase["layout"], "fit", "police spread across the frame: whole frame")
        for c in clips:
            self.assertTrue(15 <= c["end"] - c["start"] <= 40)
            self.assertLess(c["start"], 112, "the pause menu must never be clipped")
            self.assertEqual(c["status"], "test", "synthetic footage is never publishable")
            info = probe(c["video_path"])
            v = next(s for s in info["streams"] if s["codec_name"] == "h264")
            self.assertEqual((v["width"], v["height"]), (1080, 1920))
            self.assertTrue(any(s["codec_name"] == "aac" for s in info["streams"]))
            self.assertIn("#gta6", c["caption"])
        self.assertIn("jump in front of me", npc["caption"].lower(), "rules caption quotes what was said")

    def test_music_sample_is_held_for_music(self):
        root, summary, clips = self.run_root(["sample_music.mp4"])
        npc = [c for c in clips if c["start"] <= 40.2 <= c["end"]]
        self.assertEqual(len(npc), 1, [dict(c) for c in clips])
        reasons = json.loads(npc[0]["reasons"])
        self.assertTrue(any(r.startswith("music:") for r in reasons), reasons)


if __name__ == "__main__":
    unittest.main()
