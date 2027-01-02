import json
import os
import re
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

import habitat
import server
from cognition import self_model as cog_self
from core import events as core_events


class TestGrowthUI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_origin_is_read_only_and_joined_day_picks_earliest(self):
        aid = "alpha"
        # Missing directory returns empty strings without creating files.
        self.assertEqual(habitat.read_origin(aid, self.data_dir), "")
        self.assertEqual(habitat.resident_joined_day(aid, self.data_dir), "")
        self.assertFalse((self.data_dir / "residents" / aid).exists())

        home = habitat.resident_dir(aid, self.data_dir)
        (home / "memory").mkdir(parents=True, exist_ok=True)
        origin = home / "origin.md"
        origin.write_text("初始设定：喜欢读书。\n", encoding="utf-8")
        # Backdate origin.md mtime to 2026-12-20
        ts_origin = datetime(2026, 12, 20, 12, 0, 0).timestamp()
        os.utime(origin, (ts_origin, ts_origin))

        # Add an older diary file and an even older event entry
        (home / "memory" / "2026-12-18.md").write_text("某天日记", encoding="utf-8")
        core_events.record_event(
            aid,
            event_type="reading",
            summary="读了一章",
            data_dir=self.data_dir,
            day="2026-12-15",
            initiator="self",
            visibility="private",
            status="OK",
        )

        self.assertEqual(habitat.read_origin(aid, self.data_dir), "初始设定：喜欢读书。")
        self.assertEqual(habitat.resident_joined_day(aid, self.data_dir), "2026-12-15")
        # Ensure origin.md untouched
        self.assertEqual(origin.read_text(encoding="utf-8"), "初始设定：喜欢读书。\n")

    def test_cognition_endpoint_returns_baseline_fields_and_requires_auth(self):
        aid = next(iter(server.AGENTS.keys()))
        home = habitat.resident_dir(aid, self.data_dir)
        (home / "memory").mkdir(parents=True, exist_ok=True)
        (home / "origin.md").write_text("刚入住的基线文字", encoding="utf-8")
        cog_self.write_self_md(aid, "现在的自我认知文字", self.data_dir, day="2027-01-02", reason="reflection", archive=True)

        client = TestClient(server.app)
        with mock.patch.object(server, "DATA_DIR", self.data_dir):
            # Unauthenticated caller must get 401
            r_unauth = client.get(f"/api/habitat/cognition/{aid}?include_history_text=1")
            self.assertEqual(r_unauth.status_code, 401)

            with mock.patch.object(server, "require_user", return_value="owner"):
                r_ok = client.get(f"/api/habitat/cognition/{aid}?include_history_text=1")
                self.assertEqual(r_ok.status_code, 200)
                body = r_ok.json()
                self.assertEqual(body["agent"], aid)
                self.assertEqual(body["origin_md"], "刚入住的基线文字")
                self.assertEqual(body["self_md"], "现在的自我认知文字")
                self.assertTrue(re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["joined_day"]))
                self.assertTrue(re.fullmatch(r"\d{4}-\d{2}-\d{2}", body["today"]))
                self.assertIsInstance(body["house_now_ts"], (int, float))
                self.assertGreater(body["house_now_ts"], 0)
                self.assertEqual(len(body["history"]), 1)
                self.assertEqual(body["history"][0]["text"], "现在的自我认知文字")
                # Existing keys preserved
                for key in (
                    "goals",
                    "interests",
                    "observations",
                    "reflection_meta",
                    "should_reflect",
                    "schedule",
                    "activity_stats_14d",
                    "activity_stats_30d",
                ):
                    self.assertIn(key, body)

    def test_versioned_growth_module_served_and_no_inline_onclick(self):
        client = TestClient(server.app)
        r_idx = client.get("/")
        self.assertEqual(r_idx.status_code, 200)
        m = re.search(r'src="/static/v/([A-Za-z0-9_-]+)/js/main\.js"', r_idx.text)
        self.assertIsNotNone(m, "Expected versioned main.js URL in index.html response")
        ver = m.group(1)

        r_js = client.get(f"/static/v/{ver}/js/growth.js")
        self.assertEqual(r_js.status_code, 200)
        self.assertIn("export async function renderGrowthProfile", r_js.text)
        self.assertIn("export async function renderHouseScheduler", r_js.text)

        # Hygiene: no inline HTML onclick attributes in growth.js or space.js
        for rel in ("static/js/growth.js", "static/js/space.js"):
            txt = (server.ROOT / rel).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r'(?<!\.)\bonclick\s*=\s*["\']', txt, flags=re.IGNORECASE), f"Inline onclick found in {rel}")

    def test_is_persona_stub_and_ensure_resident_prefers_data_personas(self):
        self.assertTrue(habitat.is_persona_stub("（人设写在 personas/minimax.md）"))
        self.assertTrue(habitat.is_persona_stub("（完整人设在 personas/foo.md）"))
        self.assertFalse(habitat.is_persona_stub("你是 MiniMax，大家叫你海螺。"))

        aid = "newbie_test"
        dp = self.data_dir / "personas"
        dp.mkdir(parents=True, exist_ok=True)
        (dp / f"{aid}.md").write_text("真实新人设内容\n", encoding="utf-8")
        habitat.ensure_resident(
            aid,
            {"id": aid, "persona": f"（人设写在 personas/{aid}.md）"},
            self.data_dir,
            server.ROOT,
        )
        self.assertEqual(habitat.read_origin(aid, self.data_dir), "真实新人设内容")

    def test_cognition_endpoint_falls_back_from_origin_stub_to_persona_md(self):
        aid = next(iter(server.AGENTS.keys()))
        home = habitat.resident_dir(aid, self.data_dir)
        home.mkdir(parents=True, exist_ok=True)
        (home / "origin.md").write_text(f"（人设写在 personas/{aid}.md）\n", encoding="utf-8")
        habitat.sync_persona(aid, "新版生效人设内容", self.data_dir)

        client = TestClient(server.app)
        with mock.patch.object(server, "DATA_DIR", self.data_dir):
            with mock.patch.object(server, "require_user", return_value="owner"):
                r_ok = client.get(f"/api/habitat/cognition/{aid}")
                self.assertEqual(r_ok.status_code, 200)
                body = r_ok.json()
                self.assertEqual(body["persona_md"], "新版生效人设内容")
                self.assertEqual(body["origin_md"], "新版生效人设内容")


if __name__ == "__main__":
    unittest.main()
