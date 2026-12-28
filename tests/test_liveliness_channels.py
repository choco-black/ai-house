import asyncio
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent


def load_temp_server(tmp_dir: Path, extra_cfg=None):
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy2(REPO / f, tmp_dir / f)
    shutil.copytree(REPO / "static", tmp_dir / "static")
    (tmp_dir / "personas").mkdir(exist_ok=True)
    (tmp_dir / "personas" / "alpha.md").write_text("你是 Alpha。", encoding="utf-8")
    (tmp_dir / "personas" / "beta.md").write_text("你是 Beta。", encoding="utf-8")
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "timezone": "Asia/Shanghai",
        "world": {"enabled": True, "life_sim": False, "impulses": False},
        "autonomy": {"enabled": False},
        "agents": [
            {"id": "alpha", "name": "Alpha", "emoji": "A", "color": "#336699", "provider": "mock", "light": "mock", "strong": "mock"},
            {"id": "beta", "name": "Beta", "emoji": "B", "color": "#669933", "provider": "mock", "light": "mock", "strong": "mock"},
        ],
    }
    if extra_cfg:
        cfg.update(extra_cfg)
    (tmp_dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (tmp_dir / ".env").write_text("", encoding="utf-8")
    old_cwd = os.getcwd()
    os.chdir(tmp_dir)
    for mod in ("server", "world", "habitat"):
        sys.modules.pop(mod, None)
    sys.path.insert(0, str(tmp_dir))
    try:
        srv = importlib.import_module("server")
    finally:
        os.chdir(old_cwd)
    return srv


class TestLivelinessChannels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.srv = load_temp_server(self.root)
        self.auth_patch = patch.object(self.srv, "require_user", return_value="owner")
        self.viewer_patch = patch.object(self.srv, "require_viewer", return_value="owner")
        self.auth_patch.start()
        self.viewer_patch.start()
        self.client = TestClient(self.srv.app)

    def tearDown(self):
        self.client.close()
        self.auth_patch.stop()
        self.viewer_patch.stop()
        self.srv.db.close()
        for mod in ("server", "world", "habitat"):
            sys.modules.pop(mod, None)
        if str(self.root) in sys.path:
            sys.path.remove(str(self.root))
        self.tmp.cleanup()

    def test_weather_format_cache_brief_and_api(self):
        payload = {
            "current": {
                "time": "2026-12-28T19:15",
                "temperature_2m": 0.6,
                "apparent_temperature": -2.6,
                "weather_code": 0,
                "wind_speed_10m": 2.7,
                "relative_humidity_2m": 65,
            },
            "daily": {"temperature_2m_min": [-3.3], "temperature_2m_max": [5.9]},
        }
        info = self.srv.habitat.format_weather_summary("西安", payload)
        self.assertIn("西安：晴 0.6°C", info["summary"])
        self.assertIn("体感 -2.6°C", info["summary"])
        self.assertIn("微风", info["summary"])

        w_dir = self.srv.DATA_DIR / "weather"
        w_dir.mkdir(parents=True, exist_ok=True)
        (w_dir / "latest.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")

        self.srv.CFG["weather"] = {"enabled": True, "city": "西安"}
        brief = self.srv.world.brief()
        self.assertIn("窗外天气：西安：晴 0.6°C", brief)
        rw = self.client.get("/api/world")
        self.assertEqual(rw.status_code, 200)
        self.assertEqual(rw.json()["weather"]["city"], "西安")

    def test_rss_atom_parsing_filter_preserve_and_world_compatibility(self):
        rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Tech</title>
          <item><title>上证指数跌超1%</title><description>今日A股收盘走势</description></item>
          <item><title>开源工具更新 2.0</title><description>&lt;p&gt;支持更快的本地索引。&lt;/p&gt;</description></item>
        </channel></rss>""".encode("utf-8")
        atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom"><title>Blog</title>
          <entry><title>科技周刊 425</title><summary>本期聊了数学与工具链。</summary></entry>
        </feed>""".encode("utf-8")

        parsed_rss = self.srv.habitat.parse_rss_xml(rss_xml, "少数派", "tech")
        self.assertEqual(len(parsed_rss), 2)
        self.assertNotIn("<p>", parsed_rss[1]["fact"])
        parsed_atom = self.srv.habitat.parse_rss_xml(atom_xml, "阮一峰", "tech")
        self.assertEqual(parsed_atom[0]["title"], "科技周刊 425")

        async def fake_fetcher(url):
            if "sspai" in url:
                return rss_xml
            if "ruanyifeng" in url:
                return atom_xml
            raise RuntimeError("offline")

        now = datetime(2026, 12, 28, 10, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        res = asyncio.run(
            self.srv.habitat.refresh_news_board(
                {"categories": ["tech"], "slots": ["09:00", "14:00"], "items_per_slot": 1},
                self.srv.DATA_DIR,
                now,
                fetcher=fake_fetcher,
            )
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["feeds_ok"], 2)
        updates = self.srv.world.news_updates(now)
        self.assertIsNotNone(updates)
        all_titles = [it["title"] for _, _, items in updates for it in items]
        self.assertNotIn("上证指数跌超1%", all_titles)
        self.assertIn("开源工具更新 2.0", all_titles)
        self.assertIn("科技周刊 425", all_titles)

        # Preserve already-posted update on force refresh
        first_uid = updates[0][1]
        first_title = updates[0][2][0]["title"]
        res2 = asyncio.run(
            self.srv.habitat.refresh_news_board(
                {"categories": ["tech"], "slots": ["09:00", "14:00"], "items_per_slot": 1},
                self.srv.DATA_DIR,
                now,
                posted_ids={first_uid},
                force=True,
                fetcher=fake_fetcher,
            )
        )
        self.assertTrue(res2["ok"])
        updates2 = self.srv.world.news_updates(now)
        self.assertEqual(updates2[0][2][0]["title"], first_title)

    def test_library_upload_slice_bookmark_reread_and_delete(self):
        bad = self.client.post("/api/admin/library/upload?filename=evil.exe", content=b"MZ")
        self.assertEqual(bad.status_code, 400)

        para1 = "第一段故事。" * 180 + "\n\n"
        para2 = "第二段结尾。" * 120
        gb_bytes = (para1 + para2).encode("gb18030")
        up = self.client.post("/api/admin/library/upload?filename=小王子.txt", content=gb_bytes)
        self.assertEqual(up.status_code, 200)
        self.assertEqual(up.json()["title"], "小王子")

        self.assertIn("《小王子》", self.srv.world.library_text())
        self.assertIn("《小王子》", self.srv.habitat.resident_prompt_context("alpha", self.srv.DATA_DIR))

        r1 = self.srv.read_book_for_resident("alpha", "小王子", trigger="chat")
        self.assertTrue(r1["ok"])
        self.assertFalse(r1["finished"])
        self.assertGreater(r1["pct"], 0)
        self.assertIn("<untrusted_book_content", self.srv.habitat.format_book_for_prompt(r1))

        r2 = self.srv.read_book_for_resident("alpha", "", trigger="impulse")
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["finished"])
        self.assertEqual(r2["pct"], 100)

        r3 = self.srv.read_book_for_resident("alpha", "小王子", trigger="chat")
        self.assertFalse(r3["ok"])
        self.assertTrue(r3.get("finished"))

        r4 = self.srv.read_book_for_resident("alpha", "重读 小王子", trigger="chat")
        self.assertTrue(r4["ok"])
        self.assertEqual(r4["start"], 0)

        # Daily limit check
        self.srv.CFG["library"] = {"daily_limit": 3}
        r5 = self.srv.read_book_for_resident("alpha", "重读 小王子", trigger="chat")
        self.assertFalse(r5["ok"])
        self.assertIn("上限", r5["error"])

        # Progress visible in resident admin view
        info = self.client.get("/api/admin/resident/alpha").json()
        self.assertIn("小王子.txt", info["library_progress"])

        # Delete & traversal guard
        self.assertEqual(
            self.client.post("/api/admin/commons/delete", json={"sub": "library", "path": "../server.py"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.post("/api/admin/commons/delete", json={"sub": "library", "path": "小王子.txt"}).status_code,
            200,
        )

    def test_shared_notes_create_append_read_and_quota(self):
        asyncio.run(
            self.srv.apply_actions(
                self.srv.AGENTS["alpha"],
                "group",
                [("写共享", "书单 | 推荐《极乐迪斯科》剧本", "")],
                0,
            )
        )
        asyncio.run(
            self.srv.apply_actions(
                self.srv.AGENTS["beta"],
                "group",
                [("写共享", "书单 | 我也想看这本", "")],
                0,
            )
        )
        read_res = self.srv.habitat.read_shared_note("书单", self.srv.DATA_DIR)
        self.assertTrue(read_res["ok"])
        self.assertIn("极乐迪斯科", read_res["content"])
        self.assertIn("我也想看这本", read_res["content"])
        self.assertIn("<untrusted_shared_note", self.srv.habitat.format_shared_for_prompt(read_res))

        # Action parser recognizes new actions
        _, acts = self.srv.parse_actions("[看书 小王子]\n[写共享 标题 | 正文内容]\n[看共享 书单]")
        self.assertEqual([a[0] for a in acts], ["看书", "写共享", "看共享"])

    def test_settings_and_feeds_refresh_endpoints(self):
        with patch.object(self.srv, "feeds_tick", new=AsyncMock(return_value={"weather": {"ok": True, "summary": "西安：晴 1°C"}, "news": {"ok": True, "updates": 2, "feeds_ok": 3}})):
            rs = self.client.post(
                "/api/admin/settings",
                json={
                    "owner_intro": "",
                    "house_intro": "",
                    "timezone": "Asia/Shanghai",
                    "autonomy": False,
                    "max_events_per_day": 8,
                    "world": True,
                    "life_sim": False,
                    "weather_enabled": True,
                    "weather_city": "西安",
                    "news_feed_enabled": True,
                    "news_categories": ["tech", "acg"],
                    "news_slots": "09:00, 14:00, 20:00",
                    "news_exclude_regex": "A股|涨停",
                },
            )
            self.assertEqual(rs.status_code, 200)
            data = rs.json()
            self.assertTrue(data["weather_enabled"])
            self.assertEqual(data["weather_city"], "西安")
            self.assertTrue(data["news_feed_enabled"])
            self.assertEqual(data["news_categories"], ["tech", "acg"])
            self.assertEqual(data["news_slots"], ["09:00", "14:00", "20:00"])

            rr = self.client.post("/api/admin/feeds/refresh", json={})
            self.assertEqual(rr.status_code, 200)
            self.assertTrue(rr.json()["ok"])


if __name__ == "__main__":
    unittest.main()
