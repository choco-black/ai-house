import asyncio
import base64
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent
# Tiny valid JPEG header bytes for capture persistence tests
FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
FAKE_JPEG_B64 = base64.b64encode(FAKE_JPEG).decode("ascii")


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
        "context_messages": 20,
        "max_bubbles": 4,
        "sticker_gap": 8,
        "world": {"enabled": True, "life_sim": False, "impulses": False},
        "autonomy": {"enabled": False},
        "remote_worker": {
            "enabled": True,
            "ssh_host": "instabox",
            "timeout": 45,
            "daily_limit": 12,
            "max_concurrent": 1,
            "frames": 6,
        },
        "agents": [
            {"id": "alpha", "name": "Alpha", "emoji": "A", "color": "#336699", "provider": "mock", "light": "mock", "strong": "mock", "vision": True},
            {"id": "beta", "name": "Beta", "emoji": "B", "color": "#669933", "provider": "mock", "light": "mock", "strong": "mock", "vision": False, "capabilities": ["text"]},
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


class TestRemoteWorker(unittest.TestCase):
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

    def test_url_validation_and_bv_normalization(self):
        h = self.srv.habitat
        ok, norm = h.validate_remote_url("https://example.com/page")
        self.assertTrue(ok)
        self.assertEqual(norm, "https://example.com/page")

        ok, norm = h.validate_remote_url("example.com")
        self.assertTrue(ok)
        self.assertEqual(norm, "https://example.com")

        for bad in ("http://127.0.0.1:8000/", "http://localhost/admin", "http://192.168.1.1/", "http://169.254.169.254/latest", "file:///etc/passwd", "javascript:alert(1)"):
            ok, _ = h.validate_remote_url(bad)
            self.assertFalse(ok, f"should reject {bad}")

        ok, norm = h.normalize_video_target("BV1xx411c7mD")
        self.assertTrue(ok)
        self.assertEqual(norm, "https://www.bilibili.com/video/BV1xx411c7mD")

    def test_runner_parses_ibx_json_with_noise(self):
        h = self.srv.habitat

        async def fake_runner(mode, job, cfg):
            noisy_out = (
                "Warning: pseudo-terminal will not be allocated\n"
                "some stdout noise\n"
                "IBX_JSON:" + json.dumps({"ok": True, "mode": mode, "url": job.get("url", ""), "title": "Example", "text": "Hello", "method": "chromium_screenshot", "image_b64": FAKE_JPEG_B64})
            )
            return 0, noisy_out, ""

        res = asyncio.run(h.fetch_remote_webpage("https://example.com", {"ssh_host": "instabox"}, runner=fake_runner))
        self.assertTrue(res["ok"])
        self.assertEqual(res["title"], "Example")
        self.assertEqual(res["method"], "chromium_screenshot")

    def test_action_regex_precedence(self):
        said, acts = self.srv.parse_actions("[看视频画面 BV1xx411c7mD]")
        self.assertEqual(said, "")
        self.assertEqual(acts[0][0], "看视频画面")
        self.assertEqual(acts[0][1], "BV1xx411c7mD")

        said, acts = self.srv.parse_actions("[看视频 BV1xx411c7mD]")
        self.assertEqual(acts[0][0], "看视频")
        self.assertEqual(acts[0][1], "BV1xx411c7mD")

        said, acts = self.srv.parse_actions("[看网页 https://example.com]")
        self.assertEqual(acts[0][0], "看网页")
        self.assertEqual(acts[0][1], "https://example.com")

    def test_prompt_omits_remote_actions_when_disabled(self):
        self.assertIn("[看网页", self.srv.actions_prompt())
        self.assertIn("[看视频画面", self.srv.actions_prompt())
        self.srv.CFG["remote_worker"]["enabled"] = False
        self.assertNotIn("[看网页", self.srv.actions_prompt())
        self.assertNotIn("[看视频画面", self.srv.actions_prompt())

    def test_speak_followup_vision_vs_text_only(self):
        seen_images = []
        calls = []

        async def fake_generate(agent, prompt, tier, topic, web=False, turn=None):
            calls.append((agent["id"], prompt, self.srv.CURRENT_IMAGE.get()))
            seen_images.append(self.srv.CURRENT_IMAGE.get())
            if len(calls) in (1, 3):
                return "[看网页 https://example.com]"
            return "看到了页面"

        fake_web = AsyncMock(return_value={
            "ok": True,
            "mode": "webpage",
            "url": "https://example.com",
            "title": "Example Domain",
            "text": "Example Domain body text",
            "method": "chromium_screenshot",
            "image_b64": FAKE_JPEG_B64,
        })

        with patch.object(self.srv, "generate", side_effect=fake_generate), \
             patch.object(self.srv.habitat, "fetch_remote_webpage", fake_web):
            # Alpha has vision=True -> follow-up MUST receive CURRENT_IMAGE
            reply_a = asyncio.run(self.srv.speak(self.srv.AGENTS["alpha"], "group", "light", "看看网页"))
            self.assertEqual(reply_a, "看到了页面")
            self.assertIsNotNone(seen_images[1])
            self.assertIsNone(self.srv.CURRENT_IMAGE.get())

            hist_a = self.srv.habitat.list_discovery_history("alpha", self.srv.DATA_DIR, limit=5)
            self.assertEqual(len(hist_a), 1)
            self.assertTrue(hist_a[0].get("image_sha"))
            self.assertTrue(self.srv.image_path(hist_a[0]["image_sha"]).is_file())

            # Beta has vision=False -> follow-up MUST NOT receive CURRENT_IMAGE
            reply_b = asyncio.run(self.srv.speak(self.srv.AGENTS["beta"], "group", "light", "看看网页"))
            self.assertEqual(reply_b, "看到了页面")
            self.assertIsNone(seen_images[3])
            self.assertIn("不支持识图", calls[3][1])

    def test_admin_remote_endpoints_and_settings(self):
        fake_probe = AsyncMock(return_value={
            "ok": True,
            "mode": "probe",
            "hostname": "instabox-test",
            "tools": {"chromium": True, "ffmpeg": True, "yt-dlp": True, "PIL": True},
            "disk_root_free_gb": 9.5,
            "disk_data_free_gb": 16.0,
        })
        fake_frames = AsyncMock(return_value={
            "ok": True,
            "mode": "video_frames",
            "url": "https://www.bilibili.com/video/BV1xx411c7mD",
            "title": "测试分镜视频",
            "method": "bilibili_videoshot",
            "frames": 6,
            "image_b64": FAKE_JPEG_B64,
        })
        with patch.object(self.srv.habitat, "probe_remote_worker", fake_probe), \
             patch.object(self.srv.habitat, "fetch_remote_video_frames", fake_frames):
            r1 = self.client.get("/api/admin/remote/status")
            self.assertEqual(r1.status_code, 200)
            self.assertTrue(r1.json()["probe"]["ok"])
            self.assertEqual(r1.json()["probe"]["hostname"], "instabox-test")

            r2 = self.client.get("/api/admin/remote/test", params={"kind": "video_frames", "q": "BV1xx411c7mD"})
            self.assertEqual(r2.status_code, 200)
            j2 = r2.json()
            self.assertTrue(j2["ok"])
            self.assertTrue(j2["image_sha"])
            self.assertEqual(j2["image_url"], f"/img/{j2['image_sha']}.jpg")

        # Settings round-trip
        cur = self.client.get("/api/admin/settings").json()
        self.assertTrue(cur["remote_worker_enabled"])
        self.assertEqual(cur["remote_worker_host"], "instabox")

        saved = self.client.post("/api/admin/settings", json={
            "owner_intro": cur["owner_intro"],
            "timezone": cur["timezone"],
            "autonomy": cur["autonomy"],
            "max_events_per_day": cur["max_events_per_day"],
            "world": cur["world"],
            "guest_chat": cur["guest_chat"],
            "guest_world": cur["guest_world"],
            "sticker_chance": cur["sticker_chance"],
            "context_messages": cur["context_messages"],
            "remote_worker_enabled": False,
            "remote_worker_host": "instabox-dev",
            "remote_worker_timeout": 60,
            "remote_worker_daily_limit": 20,
            "remote_worker_frames": 9,
        })
        self.assertEqual(saved.status_code, 200)
        sj = saved.json()
        self.assertFalse(sj["remote_worker_enabled"])
        self.assertEqual(sj["remote_worker_host"], "instabox-dev")
        self.assertEqual(sj["remote_worker_timeout"], 60)
        self.assertEqual(sj["remote_worker_daily_limit"], 20)
        self.assertEqual(sj["remote_worker_frames"], 9)

    def test_remote_worker_script_compiles_and_has_video_fixes(self):
        h = self.srv.habitat
        code = compile(h.REMOTE_WORKER_SCRIPT, "<ibx>", "exec")
        self.assertIsNotNone(code)
        self.assertIn("finger/spi", h.REMOTE_WORKER_SCRIPT)
        self.assertIn("hq{idx}.jpg", h.REMOTE_WORKER_SCRIPT)
        self.assertIn("youtube_thumbs", h.REMOTE_WORKER_SCRIPT)

    def test_format_remote_youtube_thumbs_prompt(self):
        h = self.srv.habitat
        txt = h.format_remote_for_prompt(
            "video_frames",
            {
                "ok": True,
                "title": "Sample YT",
                "url": "https://www.youtube.com/watch?v=9SNxScDNHBQ",
                "method": "youtube_thumbs",
                "frames": 4,
                "image_sha": "abc123",
            },
            can_see_image=True,
        )
        self.assertIn("4 帧", txt)
        self.assertIn("不要脑补", txt)

    def test_agy_model_has_effort(self):
        fn = self.srv._agy_model_has_effort
        self.assertTrue(fn("gemini-4-hydrogen-low"))
        self.assertTrue(fn("Gemini Neon (High)"))
        self.assertTrue(fn("claude-opus-5-5-high"))
        self.assertTrue(fn("gemini-4-neon-xhigh"))
        self.assertFalse(fn("claude-sonnet-5-5"))
        self.assertFalse(fn("gemini-helium"))
        self.assertFalse(fn(""))

    def test_admin_route_strips_cli_stale_fields(self):
        r_cli = self.client.post("/api/admin/route", json={
            "id": "agy_test",
            "name": "AGY Test",
            "provider": "agy_cli",
            "base_url": "https://api.example.com/v1",
            "key_env": "GEMINI_API_KEY",
            "light": "gemini-4-hydrogen-low",
            "strong": "gemini-4-neon-high",
        })
        self.assertEqual(r_cli.status_code, 200)
        rc = r_cli.json()["route"]
        self.assertEqual(rc.get("base_url", ""), "")
        self.assertEqual(rc.get("key_env", ""), "")
        self.assertEqual(rc.get("light"), "gemini-4-hydrogen-low")
        self.assertEqual(rc.get("strong"), "gemini-4-neon-high")

        r_api = self.client.post("/api/admin/route", json={
            "id": "api_test",
            "name": "API Test",
            "provider": "api",
            "base_url": "https://api.example.com/v1",
            "key_env": "EXAMPLE_API_KEY",
            "light": "demo-model",
        })
        self.assertEqual(r_api.status_code, 200)
        ra = r_api.json()["route"]
        self.assertEqual(ra.get("base_url"), "https://api.example.com/v1")
        self.assertEqual(ra.get("key_env"), "EXAMPLE_API_KEY")

    def test_bilibili_video_provider_uses_spi_cookie(self):
        h = self.srv.habitat
        calls = []

        class FakeResp:
            def __init__(self, status_code, payload=None, content=b""):
                self.status_code = status_code
                self._payload = payload or {}
                self.content = content

            def json(self):
                return self._payload

        class FakeClient:
            async def get(self, url, params=None, headers=None, timeout=None, follow_redirects=False):
                calls.append((url, dict(headers or {})))
                if "finger/spi" in url:
                    return FakeResp(200, {"code": 0, "data": {"b_3": "B3TEST", "b_4": "B4TEST"}})
                if "web-interface/view" in url:
                    return FakeResp(200, {
                        "code": 0,
                        "data": {
                            "title": "Test Bili",
                            "owner": {"name": "Tester"},
                            "tname": "Tech",
                            "duration": 65,
                            "stat": {"view": 100, "like": 10, "coin": 5},
                            "desc": "hello",
                            "cid": 12345,
                        },
                    })
                return FakeResp(200, content=b"<i><d>nice</d></i>")

        res = asyncio.run(h._prov_bilibili_video(FakeClient(), "BV1xx411c7mD", {}))
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["title"], "Test Bili")
        view_calls = [hdrs for url, hdrs in calls if "web-interface/view" in url]
        self.assertEqual(len(view_calls), 1)
        self.assertEqual(view_calls[0].get("Cookie"), "buvid3=B3TEST; buvid4=B4TEST")


if __name__ == "__main__":
    unittest.main()
