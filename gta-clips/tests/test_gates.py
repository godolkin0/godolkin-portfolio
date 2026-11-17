"""decide(): every promise about what gets held, in one place."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from clipper.gates import decide

CFG = {
    "page": {"game_release": "2026-11-19"},
    "publishing": {"service": "tiktok"},
    "review": {"hold_unclear_rights": True, "hold_spoilers": True, "spoiler_keywords": ["ending", "dies"],
               "max_cinematic_fraction": 0.5, "hold_music": True, "music_threshold": 0.5, "hold_in_game_tv": True,
               "min_caption_confidence": 0.6},
}
AFTER = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)
BEFORE = datetime(2026, 11, 17, 12, tzinfo=timezone.utc)
OWN = {"kind": "own"}


def facts(**kw):
    base = {"source_id": "me", "recorded_at": "2026-11-24T20:00:00Z", "transcript": "", "music_score": 0.0,
            "cinematic_fraction": 0.0, "caption_confidence": 1.0, "model_flags": {}, "story_folder": False}
    base.update(kw)
    return base


class Gates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "permissions").mkdir()
        (self.root / "permissions" / "ok.png").write_bytes(b"x")

    def tearDown(self):
        self.tmp.cleanup()

    def d(self, f, src=OWN, now=AFTER):
        return decide(f, src, CFG, self.root, now)

    def test_clean_own_clip_is_ready(self):
        self.assertEqual(self.d(facts()), ("ready", []))

    def test_unknown_source_held(self):
        status, why = self.d(facts(source_id="randomguy"), src=None)
        self.assertEqual(status, "held")
        self.assertIn("rights:unknown_source:randomguy", why)

    def creator(self, **kw):
        c = {"kind": "creator", "handle": "@c", "credit": "Footage: @c", "permission_file": "permissions/ok.png",
             "platforms": ["tiktok"], "allows_editing": True, "expires": ""}
        c.update(kw)
        return c

    def test_creator_with_everything_is_ready(self):
        self.assertEqual(self.d(facts(source_id="c"), src=self.creator())[0], "ready")

    def test_creator_missing_permission_file_held(self):
        status, why = self.d(facts(source_id="c"), src=self.creator(permission_file="permissions/none.png"))
        self.assertEqual(status, "held")
        self.assertIn("rights:permission_file_not_found", why)

    def test_creator_platform_expiry_editing(self):
        self.assertIn("rights:not_allowed_on:tiktok", self.d(facts(), src=self.creator(platforms=["youtube"]))[1])
        self.assertIn("rights:permission_expired", self.d(facts(), src=self.creator(expires="2026-01-01"))[1])
        self.assertIn("rights:editing_not_allowed", self.d(facts(), src=self.creator(allows_editing=False))[1])

    def test_pre_release_footage_held(self):
        self.assertIn("release:pre_release_footage", self.d(facts(recorded_at="2026-11-10T10:00:00Z"))[1])
        self.assertIn("release:pre_release_footage", self.d(facts(recorded_at=None), now=BEFORE)[1])
        self.assertEqual(self.d(facts(recorded_at=None), now=AFTER)[0], "ready")

    def test_spoiler_signals(self):
        self.assertIn("spoiler:story_folder", self.d(facts(story_folder=True))[1])
        self.assertIn("spoiler:keyword:ending", self.d(facts(transcript="that was the true ending"))[1])
        self.assertIn("spoiler:cinematic_bars", self.d(facts(cinematic_fraction=0.8))[1])
        self.assertIn("spoiler:model_flag", self.d(facts(model_flags={"spoiler_risk": "high"}))[1])

    def test_music_tv_caption(self):
        self.assertTrue(any(r.startswith("music:detected") for r in self.d(facts(music_score=0.7))[1]))
        self.assertIn("music:speech_model_heard_music", self.d(facts(music_hint=True))[1])
        self.assertIn("policy:in_game_tv", self.d(facts(model_flags={"in_game_tv": True}))[1])
        self.assertIn("caption:low_confidence", self.d(facts(caption_confidence=0.4))[1])

    def test_weak_is_skipped_and_test_never_ready(self):
        self.assertEqual(self.d(facts(model_flags={"weak": True}))[0], "skipped")
        self.assertEqual(self.d(facts(source_id="sample"), src={"kind": "test"})[0], "test")


if __name__ == "__main__":
    unittest.main()
