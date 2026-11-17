"""Publishing against a scripted fake Buffer: drafts, dedupe, retries, reconcile, pause, release gate."""
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from clipper import config, publish
from clipper.buffer_api import Buffer, BufferError
from clipper.db import DB, now_iso

ROOT = Path(__file__).resolve().parent.parent
AFTER_RELEASE = datetime(2026, 11, 25, 12, tzinfo=timezone.utc)


class FakeBuffer(Buffer):
    def __init__(self):
        super().__init__("test-key")
        self.created: list[dict] = []
        self.remote: dict[str, dict] = {}
        self.script: list = []            # per create call: None = succeed, or a BufferError to raise
        self.land_before_error = False    # simulate "request landed, response lost"

    def organizations(self):
        return [{"id": "org1", "name": "me"}]

    def channels(self, org_id):
        return [{"id": "ch_tt", "service": "tiktok", "name": "vicewitness"},
                {"id": "ch_ig", "service": "instagram", "name": "ig"}]

    def create_post(self, inp):
        err = self.script.pop(0) if self.script else None
        if err is None or self.land_before_error:
            pid = f"p{len(self.remote) + 1}"
            status = "draft" if inp.get("saveToDraft") else "scheduled"
            post = {"id": pid, "text": inp["text"], "status": status, "dueAt": "2026-11-26T18:10:00Z",
                    "schedulingType": inp["schedulingType"], "createdAt": now_iso(), "channelId": inp["channelId"]}
            self.remote[pid] = post
            self.created.append(inp)
        if err is not None:
            raise err
        return post

    def posts(self, org_id, channel_ids, since_iso, first=100):
        return [p for p in self.remote.values() if p["channelId"] in channel_ids]

    def post(self, post_id):
        return self.remote.get(post_id)


class FakeHost:
    enabled = True
    prefix = "clips"

    def key_for(self, token, clip_id):
        return f"clips/{token}/{clip_id}.mp4"

    def url_for(self, key):
        return f"https://cdn.example.test/{key}"

    def upload(self, local, key):
        return self.url_for(key)

    def delete(self, key):
        pass

    def why_disabled(self):
        return ""


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        shutil.copy2(ROOT / "config.toml", root / "config.toml")
        shutil.copy2(ROOT / "sources.toml", root / "sources.toml")
        with mock.patch.dict("os.environ", {"CLIPPER_ROOT": str(root)}):
            self.cfg = config.load(root)
        self.cfg.raw["publishing"]["extra_services"] = []
        self.db = DB(self.cfg.state_dir / "clips.db")
        video = root / "clip.mp4"
        video.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"0" * 1000)
        self.db.x("INSERT INTO recordings(id, path, original_name, source_id, status, created_at, updated_at) "
                  "VALUES('r1','x','x.mp4','me','done',?,?)", (now_iso(), now_iso()))
        self.db.x("INSERT INTO clips(id, recording_id, start, end, peak, score, status, caption, video_path, "
                  "thumb_offset_ms, created_at, updated_at) VALUES('c1','r1',0,20,10,2,'ready',?,?,9000,?,?)",
                  ("“Bro what” \U0001F480\n\n#gta6 #gtavi", str(video), now_iso(), now_iso()))
        self.fake = FakeBuffer()
        self.patches = [mock.patch.object(publish, "verify_url", return_value=(True, "ok"))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def pub(self, now=AFTER_RELEASE):
        p = publish.Publisher(self.cfg, self.db)
        p.buffer, p.host, p.now = self.fake, FakeHost(), now
        return p

    def post_row(self):
        return self.db.one("SELECT * FROM posts WHERE clip_id = 'c1'")

    def test_default_is_a_draft_and_never_posts_twice(self):
        self.pub().publish_ready()
        self.assertEqual(len(self.fake.created), 1)
        self.assertTrue(self.fake.created[0]["saveToDraft"], "auto_publish=false must create a draft")
        self.assertEqual(self.fake.created[0]["assets"][0]["video"]["metadata"]["thumbnailOffset"], 9000)
        self.assertEqual(self.post_row()["state"], "draft")
        self.db.update("clips", "id", "c1", status="ready")      # even if something re-readies it
        self.pub().publish_ready()
        self.assertEqual(len(self.fake.created), 1, "second run must not create a second post")

    def test_auto_publish_switch_schedules(self):
        self.cfg.raw["publishing"]["auto_publish"] = True
        self.pub().publish_ready()
        self.assertFalse(self.fake.created[0]["saveToDraft"])
        self.assertEqual(self.post_row()["state"], "scheduled")

    def test_timeout_after_landing_is_reconciled_not_reposted(self):
        self.fake.script = [BufferError("ambiguous", "timed out")]
        self.fake.land_before_error = True
        p = self.pub()
        p.publish_ready()
        self.assertEqual(self.post_row()["state"], "unknown")
        self.fake.land_before_error = False
        self.pub(AFTER_RELEASE + timedelta(hours=1)).publish_ready()
        self.assertEqual(len(self.fake.created), 1, "the landed post must be adopted, not duplicated")
        self.assertEqual(self.post_row()["state"], "draft")
        self.assertEqual(self.post_row()["buffer_post_id"], "p1")

    def test_transient_error_backs_off_then_succeeds(self):
        self.fake.script = [BufferError("transient", "502")]
        self.pub().publish_ready()
        row = self.post_row()
        self.assertEqual(row["state"], "retry")
        self.pub(AFTER_RELEASE + timedelta(seconds=30)).publish_ready()
        self.assertEqual(len(self.fake.created), 0, "must wait for the backoff")
        self.pub(AFTER_RELEASE + timedelta(hours=2)).publish_ready()
        self.assertEqual(len(self.fake.created), 1)
        self.assertEqual(self.post_row()["state"], "draft")

    def test_duplicate_error_adopts_existing(self):
        self.fake.remote["p9"] = {"id": "p9", "text": "“Bro what” \U0001F480\n\n#gta6 #gtavi", "status": "draft",
                                  "channelId": "ch_tt", "createdAt": now_iso()}
        self.fake.script = [BufferError("duplicate", "already exists")]
        self.pub().publish_ready()
        self.assertEqual(self.post_row()["buffer_post_id"], "p9")

    def test_permanent_error_fails_loudly_and_stops(self):
        self.fake.script = [BufferError("permanent", "PostInvalidInputError: video too short")]
        self.pub().publish_ready()
        self.assertEqual(self.post_row()["state"], "failed")
        self.assertEqual(self.db.one("SELECT status FROM clips WHERE id='c1'")["status"], "failed")
        self.assertTrue(self.db.one("SELECT 1 FROM events WHERE kind='post_failed'"))
        self.pub(AFTER_RELEASE + timedelta(days=1)).publish_ready()
        self.assertEqual(len(self.fake.created), 0)

    def test_pause_and_release_gate(self):
        self.db.set("paused", True)
        self.pub().publish_ready()
        self.assertEqual(self.fake.created, [])
        self.db.set("paused", False)
        self.pub(datetime(2026, 11, 18, 12, tzinfo=timezone.utc)).publish_ready()
        self.assertEqual(self.fake.created, [], "nothing posts before launch day")

    def test_daily_cap(self):
        self.cfg.raw["publishing"]["max_posts_per_day"] = 0
        self.pub().publish_ready()
        self.assertEqual(self.fake.created, [])
        self.assertTrue(self.db.one("SELECT 1 FROM events WHERE kind='daily_cap'"))

    def test_sync_marks_published(self):
        self.cfg.raw["publishing"]["auto_publish"] = True
        self.pub().publish_ready()
        self.fake.remote["p1"].update(status="sent", sentAt="2026-11-26T18:10:05Z",
                                      externalLink="https://www.tiktok.com/@vicewitness/video/1")
        self.pub(AFTER_RELEASE + timedelta(days=1, hours=7)).sync()
        self.assertEqual(self.post_row()["state"], "sent")
        self.assertEqual(self.db.one("SELECT status FROM clips WHERE id='c1'")["status"], "published")

    def test_notification_mode_writes_manual_kit(self):
        self.cfg.raw["publishing"]["notification_publishing"] = True
        self.pub().publish_ready()
        kit = self.cfg.out_dir / "manual" / "c1"
        self.assertTrue((kit / "video.mp4").exists() and (kit / "caption.txt").exists())
        self.assertIn("TikTok -> + -> Upload", (kit / "STEPS.txt").read_text())

    def test_rate_limit_headers_parsed(self):
        class H:
            def get_all(self, name):
                return {"RateLimit": ['"150-in-15min";r=10;t=897'],
                        "RateLimit-Policy": ['"150-in-15min";q=150;w=900;pk=:x:']}.get(name)
        b = Buffer("k")
        b._read_limits(H())
        self.assertEqual(b.limits[900], (10, 150))
        self.assertTrue(b.budget_low(0.15))


if __name__ == "__main__":
    unittest.main()
