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
FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
FAKE_JPEG_B64 = base64.b64encode(FAKE_JPEG).decode("ascii")


def load_temp_server(tmp_dir: Path, extra_rw=None):
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy2(REPO / f, tmp_dir / f)
    shutil.copytree(REPO / "static", tmp_dir / "static")
    (tmp_dir / "personas").mkdir(exist_ok=True)
    (tmp_dir / "personas" / "alpha.md").write_text("你是 Alpha。", encoding="utf-8")
    (tmp_dir / "personas" / "beta.md").write_text("你是 Beta。", encoding="utf-8")
    rw = {
        "enabled": True,
        "ssh_host": "instabox",
        "timeout": 45,
        "daily_limit": 12,
        "max_concurrent": 1,
        "frames": 6,
        "workshop_enabled": True,
        "workshop_root": "/data/workspace/ai-house",
        "workshop_daily_limit": 5,
        "workshop_max_steps": 4,
        "workshop_timeout": 90,
        "desktop_url": "",
    }
    if extra_rw:
        rw.update(extra_rw)
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "timezone": "Asia/Shanghai",
        "context_messages": 20,
        "max_bubbles": 4,
        "sticker_gap": 8,
        "world": {"enabled": True, "life_sim": False, "impulses": False},
        "autonomy": {"enabled": False},
        "remote_worker": rw,
        "agents": [
            {"id": "alpha", "name": "Alpha", "emoji": "A", "color": "#336699", "provider": "mock", "light": "mock", "strong": "mock", "vision": True},
            {"id": "beta", "name": "Beta", "emoji": "B", "color": "#669933", "provider": "mock", "light": "mock", "strong": "mock", "vision": False, "capabilities": ["text"]},
        ],
    }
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


class TestWorkshop(unittest.TestCase):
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

    def test_remote_worker_script_compiles_and_guards(self):
        h = self.srv.habitat
        code = compile(h.REMOTE_WORKER_SCRIPT, "<ibx_workshop>", "exec")
        self.assertIsNotNone(code)
        ns = {}
        exec(code, ns)

        # Path guard inside temporary workspace
        ws = self.root / "ws_alpha"
        ws.mkdir()
        target, rel = ns["safe_ws_file"](ws, "sub/index.html")
        self.assertEqual(rel, "sub/index.html")
        self.assertTrue(target.is_relative_to(ws.resolve()))
        for bad in ("../escape.txt", "/etc/passwd", "a/../../b", ""):
            with self.assertRaises(ValueError):
                ns["safe_ws_file"](ws, bad)

        # Destructive command blocklist
        for bad_cmd in ("rm -rf /", "sudo apt install x", "cat /etc/cloudflared/token", "shutdown -h now", "dd if=/dev/zero of=/dev/sda"):
            ok, _ = ns["check_safe_cmd"](bad_cmd)
            self.assertFalse(ok, f"should block: {bad_cmd}")
        ok, _ = ns["check_safe_cmd"]("python3 plot.py")
        self.assertTrue(ok)

    def test_parse_workshop_plan_variants(self):
        h = self.srv.habitat
        fenced = '好的\n```json\n{"thought":"ok","writes":[{"path":"a.py","content":"print(1)"}],"commands":["python3 a.py"],"preview":"out.png","publish":["a.py"],"project_name":"demo-app","done":true,"summary":"完成"}\n```'
        p1 = h.parse_workshop_plan(fenced)
        self.assertFalse(p1["parse_fallback"])
        self.assertTrue(p1["done"])
        self.assertEqual(p1["writes"][0]["path"], "a.py")
        self.assertEqual(p1["commands"], ["python3 a.py"])
        self.assertEqual(p1["project_name"], "demo-app")

        plain = "无法生成 JSON，纯文本回复"
        p2 = h.parse_workshop_plan(plain)
        self.assertTrue(p2["parse_fallback"])
        self.assertFalse(p2["truncated_json"])
        self.assertTrue(p2["done"])
        self.assertEqual(p2["summary"], plain)

        # Truncated outer JSON containing a complete inner object must NOT be mis-parsed
        trunc = '{"thought":"ok","writes":[{"path":"index.html","content":"<script>const x = {\\"a\\": 1};</script>'
        p3 = h.parse_workshop_plan(trunc)
        self.assertTrue(p3["parse_fallback"])
        self.assertTrue(p3["truncated_json"])
        self.assertEqual(p3["writes"], [])
        self.assertEqual(p3["summary"], "")

    def test_save_and_list_commons_projects_recursive(self):
        h = self.srv.habitat
        synced = [
            {"path": "index.html", "size": 12, "content_b64": base64.b64encode(b"<h1>hi</h1>").decode("ascii")},
            {"path": "assets/app.js", "size": 10, "content_b64": base64.b64encode(b"console.log(1)").decode("ascii")},
            {"path": "../bad.txt", "size": 3, "content_b64": base64.b64encode(b"bad").decode("ascii")},
        ]
        saved = h.save_workshop_project_files("alpha", "pixel-clock", synced, self.srv.DATA_DIR)
        self.assertEqual(saved, ["alpha/pixel-clock/index.html", "alpha/pixel-clock/assets/app.js"])
        listed = h.list_commons_sub_files("projects", self.srv.DATA_DIR)
        self.assertIn("alpha/pixel-clock/index.html", listed)
        self.assertIn("alpha/pixel-clock/assets/app.js", listed)
        info = h.read_commons_file("projects", "alpha/pixel-clock/index.html", self.srv.DATA_DIR)
        self.assertIn("<h1>hi</h1>", info["content"])

    def test_action_regex_and_prompt_gating(self):
        said, acts = self.srv.parse_actions("[进工坊 写一个番茄钟网页]")
        self.assertEqual(said, "")
        self.assertEqual(acts[0][0], "进工坊")
        self.assertEqual(acts[0][1], "写一个番茄钟网页")

        self.assertIn("[进工坊", self.srv.actions_prompt())
        self.assertIn("[进工坊", self.srv.impulse_prompt())
        self.srv.CFG["remote_worker"]["workshop_enabled"] = False
        self.assertNotIn("[进工坊", self.srv.actions_prompt())
        self.assertNotIn("[进工坊", self.srv.impulse_prompt())

    def test_run_workshop_task_multistep_and_publish(self):
        plan_step1 = json.dumps({
            "thought": "create html and script",
            "writes": [{"path": "index.html", "content": "<h1>Clock</h1>"}],
            "commands": ["echo built"],
            "preview": "index.html",
            "publish": ["index.html"],
            "project_name": "mini-clock",
            "done": False,
            "summary": "",
        }, ensure_ascii=False)
        plan_step2 = json.dumps({
            "thought": "all good",
            "writes": [],
            "commands": [],
            "preview": "",
            "publish": [],
            "project_name": "mini-clock",
            "done": True,
            "summary": "做好了简约时钟网页。",
        }, ensure_ascii=False)

        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        fake_exec = AsyncMock(return_value={
            "ok": True,
            "workspace": "/data/workspace/ai-house/alpha",
            "changed_files": ["index.html"],
            "command_results": [{"cmd": "echo built", "rc": 0, "stdout": "built\n", "stderr": ""}],
            "files": [{"path": "index.html", "size": 14}],
            "preview_path": "index.html",
            "preview_b64": FAKE_JPEG_B64,
            "desktop_opened": False,
            "synced_files": [{"path": "index.html", "size": 14, "content_b64": base64.b64encode(b"<h1>Clock</h1>").decode("ascii")}],
        })
        fake_gen = AsyncMock(side_effect=[plan_step1, plan_step2])

        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec), \
             patch.object(self.srv, "generate", fake_gen):
            res, img_p = asyncio.run(self.srv.run_workshop_task("alpha", "做个时钟", publish=True, trigger="admin", hold_lock=True))

        self.assertTrue(res["ok"])
        self.assertEqual(res["status"], "COMPLETED")
        self.assertEqual(res["steps"], 2)
        self.assertEqual(res["published_files"], ["alpha/mini-clock/index.html"])
        self.assertTrue(res["image_sha"])
        self.assertIsNotNone(img_p)
        self.assertTrue(img_p.is_file())
        self.assertEqual(self.srv.habitat.load_state("alpha", self.srv.DATA_DIR)["status"], "HOME")
        self.assertEqual(len(self.srv.habitat.list_work_logs("alpha", self.srv.DATA_DIR)), 1)
        self.assertEqual(len(self.srv.habitat.list_discovery_history("alpha", self.srv.DATA_DIR)), 1)

    def test_speak_workshop_no_deadlock_and_attaches_preview(self):
        seen_imgs = []
        plan_done = json.dumps({
            "thought": "draw wave",
            "writes": [{"path": "wave.png", "content": ""}],
            "commands": ["echo ok"],
            "preview": "wave.png",
            "publish": ["wave.png"],
            "project_name": "wave",
            "done": True,
            "summary": "画好了波形图。",
        }, ensure_ascii=False)

        async def fake_generate(agent, prompt, tier, topic, web=False, turn=None):
            seen_imgs.append(self.srv.CURRENT_IMAGE.get())
            if len(seen_imgs) == 1:
                return "[进工坊 画张波形图]"
            if len(seen_imgs) == 2:
                return plan_done
            return "波形图画好啦，发出来给你看"

        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        fake_exec = AsyncMock(return_value={
            "ok": True,
            "workspace": "/data/workspace/ai-house/alpha",
            "changed_files": ["wave.png"],
            "command_results": [{"cmd": "echo ok", "rc": 0, "stdout": "ok", "stderr": ""}],
            "files": [{"path": "wave.png", "size": len(FAKE_JPEG)}],
            "preview_path": "wave.png",
            "preview_b64": FAKE_JPEG_B64,
            "desktop_opened": False,
            "synced_files": [],
        })

        with patch.object(self.srv, "generate", side_effect=fake_generate), \
             patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec):
            reply = asyncio.run(asyncio.wait_for(self.srv.speak(self.srv.AGENTS["alpha"], "group", "light", "画个图"), timeout=5))

        self.assertEqual(reply, "波形图画好啦，发出来给你看")
        self.assertIsNotNone(seen_imgs[2])
        self.assertIsNone(self.srv.CURRENT_IMAGE.get())
        rows = self.srv.recent("group", 5)
        self.assertTrue(any("[图片:" in r["text"] for r in rows))

    def test_admin_workshop_endpoints_and_settings(self):
        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": [{"path": "demo.txt", "size": 5}], "display_x1": True, "disk_data_free_gb": 15.8})
        fake_read = AsyncMock(return_value={"ok": True, "path": "demo.txt", "size": 5, "binary": False, "is_image": False, "truncated": False, "content": "hello"})
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "read_remote_workshop_file", fake_read):
            r_files = self.client.get("/api/admin/remote/workshop/alpha/files")
            self.assertEqual(r_files.status_code, 200)
            self.assertEqual(r_files.json()["files"][0]["path"], "demo.txt")

            r_file = self.client.get("/api/admin/remote/workshop/alpha/file", params={"path": "demo.txt"})
            self.assertEqual(r_file.status_code, 200)
            self.assertEqual(r_file.json()["content"], "hello")

        cur = self.client.get("/api/admin/settings").json()
        self.assertTrue(cur["remote_worker_workshop_enabled"])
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
            "remote_worker_workshop_enabled": False,
            "remote_worker_workshop_daily_limit": 8,
            "remote_worker_workshop_max_steps": 3,
            "remote_worker_workshop_timeout": 120,
            "remote_worker_desktop_url": "https://desktop.example.com",
        })
        self.assertEqual(saved.status_code, 200)
        sj = saved.json()
        self.assertFalse(sj["remote_worker_workshop_enabled"])
        self.assertEqual(sj["remote_worker_workshop_daily_limit"], 8)
        self.assertEqual(sj["remote_worker_workshop_max_steps"], 3)
        self.assertEqual(sj["remote_worker_workshop_timeout"], 120)
        self.assertEqual(sj["remote_worker_desktop_url"], "https://desktop.example.com")

    def test_generate_propagates_min_max_tokens_and_gen_api_length_error(self):
        # Pooled route max_tokens=6000 must NOT overwrite agent _min_max_tokens=16384
        self.srv.CFG["routes"] = {
            "pool_api": {
                "name": "Pool API",
                "provider": "api",
                "base_url": "https://api.example.com/v1",
                "model": "reasoner",
                "max_tokens": 6000,
            }
        }
        seen_max = []

        async def fake_gen_api(route, model, prompt, tier, topic):
            seen_max.append(route.get("max_tokens"))
            return "ok"

        ag = {
            "id": "alpha",
            "name": "Alpha",
            "provider": "api",
            "preferred_routes": [{"route": "pool_api", "model": "reasoner"}],
            "fallbacks": [],
            "_min_max_tokens": 16384,
            "max_tokens": 16384,
        }
        with patch.dict(self.srv.PROVIDERS, {"api": fake_gen_api}):
            out = asyncio.run(self.srv.generate(ag, "hi", "strong", "t"))
        self.assertEqual(out, "ok")
        self.assertEqual(seen_max, [16384])

        # gen_api raises clear error on finish_reason=length with empty content
        class FakeResp:
            status_code = 200
            text = ""

            def json(self):
                return {
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 16384},
                }

        class FakeClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                return FakeResp()

        with patch.object(self.srv.httpx, "AsyncClient", FakeClient):
            with self.assertRaises(RuntimeError) as ctx:
                asyncio.run(self.srv.gen_api(
                    {"provider": "api", "base_url": "https://api.example.com/v1", "max_tokens": 6000, "_min_max_tokens": 16384},
                    "reasoner",
                    "hi",
                    "strong",
                    "t",
                ))
        self.assertIn("16384", str(ctx.exception))

        # _strict_complete raises on finish_reason=length even with non-empty truncated content
        class FakeTruncResp:
            status_code = 200
            text = ""

            def json(self):
                return {
                    "choices": [{"finish_reason": "length", "message": {"content": '{"thought":"half"'}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 32768},
                }

        class FakeTruncClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                return FakeTruncResp()

        with patch.object(self.srv.httpx, "AsyncClient", FakeTruncClient):
            with self.assertRaises(RuntimeError) as ctx2:
                asyncio.run(self.srv.gen_api(
                    {"provider": "api", "base_url": "https://api.example.com/v1", "max_tokens": 6000, "_min_max_tokens": 32768, "_strict_complete": True},
                    "fast-model",
                    "hi",
                    "strong",
                    "t",
                ))
        self.assertIn("截断", str(ctx2.exception))

        # 400 max_tokens range rejection clamps to 8192 and retries once
        posted_caps = []

        class FakeClampClient:
            def __init__(self, *a, **kw):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def post(self, *a, **kw):
                cap = kw["json"]["max_tokens"]
                posted_caps.append(cap)
                if cap > 8192:
                    class BadResp:
                        status_code = 400
                        text = "max_tokens exceeds limit 8192"
                    return BadResp()

                class OkResp:
                    status_code = 200
                    text = ""

                    def json(self):
                        return {
                            "choices": [{"finish_reason": "stop", "message": {"content": "ok-clamped"}}],
                            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                        }
                return OkResp()

        with patch.object(self.srv.httpx, "AsyncClient", FakeClampClient):
            clamped_out = asyncio.run(self.srv.gen_api(
                {"provider": "api", "base_url": "https://api.example.com/v1", "max_tokens": 6000, "_min_max_tokens": 32768},
                "fast-model",
                "hi",
                "strong",
                "t",
            ))
        self.assertEqual(clamped_out, "ok-clamped")
        self.assertEqual(posted_caps, [32768, 6000])

    def test_run_workshop_task_prefers_chat_api_and_skips_opencode_cli_fallback(self):
        self.srv.CFG["routes"] = {
            "pool_api": {
                "name": "Pool API",
                "provider": "api",
                "base_url": "https://api.example.com/v1",
                "model": "fast-model",
                "max_tokens": 6000,
            },
            "pool_cli": {
                "name": "Pool CLI",
                "provider": "opencode_cli",
                "model": "opencode-go/fast-model",
            },
        }
        self.srv.AGENTS["alpha"]["slots"] = {
            "chat": {"route": "pool_api", "model": "fast-model"},
            "think": {"route": "pool_api", "model": "think-model"},
        }
        self.srv.AGENTS["alpha"]["fallbacks"] = [
            {"route": "pool_cli", "model": "opencode-go/fast-model"}
        ]
        captured = {}

        async def fake_gen(plan_agent, prompt, tier, topic):
            captured["primary_model"] = plan_agent.get("model") or plan_agent.get("strong")
            captured["min_max_tokens"] = plan_agent.get("_min_max_tokens")
            captured["strict_complete"] = plan_agent.get("_strict_complete")
            captured["fallbacks"] = list(plan_agent.get("fallbacks") or [])
            captured["prompt"] = prompt
            return json.dumps({
                "thought": "done",
                "writes": [],
                "commands": [],
                "preview": "",
                "publish": [],
                "project_name": "",
                "done": True,
                "summary": "已检查完毕",
            }, ensure_ascii=False)

        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv, "generate", side_effect=fake_gen):
            res, _ = asyncio.run(self.srv.run_workshop_task("alpha", "做个音效板", publish=False, trigger="admin", hold_lock=True))

        self.assertTrue(res["ok"])
        self.assertEqual(captured["primary_model"], "fast-model")
        self.assertEqual(captured["min_max_tokens"], 32768)
        self.assertTrue(captured["strict_complete"])
        self.assertEqual(captured["fallbacks"], [{"route": "pool_api", "model": "think-model"}])
        self.assertIn("严禁调用本地文件/终端工具", captured["prompt"])

        # Explicit slots.workshop overrides both chat and think
        self.srv.AGENTS["alpha"]["slots"]["workshop"] = {"route": "pool_api", "model": "custom-ws-model"}
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv, "generate", side_effect=fake_gen):
            res2, _ = asyncio.run(self.srv.run_workshop_task("alpha", "再测一次", publish=False, trigger="admin", hold_lock=True))
        self.assertTrue(res2["ok"])
        self.assertEqual(captured["primary_model"], "custom-ws-model")
        self.assertEqual(
            captured["fallbacks"],
            [{"route": "pool_api", "model": "fast-model"}, {"route": "pool_api", "model": "think-model"}],
        )

    def test_generate_vision_with_string_fallback_no_crash(self):
        img_path = self.root / "vis_test.jpg"
        img_path.write_bytes(FAKE_JPEG)
        self.srv.CFG["routes"] = {
            "pool_vis": {
                "name": "Pool Vision",
                "provider": "api",
                "base_url": "https://api.example.com/v1",
                "model": "m2",
                "vision": True,
                "capabilities": ["text", "vision"],
            },
            "cli_no_vis": {
                "name": "CLI No Vision",
                "provider": "agy_cli",
                "model": "cli-m",
                "capabilities": ["text", "tools"],
            },
        }
        ag = {
            "id": "gemini_t",
            "name": "GeminiT",
            "provider": "gemini_api",
            "key_env": "GEMINI_API_KEY",
            "light": "g-flash",
            "strong": "g-pro",
            "vision": True,
            "slots": {"vision": "gemini_t"},
            "fallbacks": [{"route": "pool_vis", "model": "m2"}, "cli_no_vis"],
        }
        seen = []

        async def fake_gemini_api(route, model, prompt, tier, topic):
            seen.append(("gemini_api", model))
            raise RuntimeError("boom")

        async def fake_api(route, model, prompt, tier, topic):
            seen.append(("api", model))
            return "看到了测试图"

        tok = self.srv.CURRENT_IMAGE.set(img_path)
        try:
            with patch.dict(self.srv.PROVIDERS, {"gemini_api": fake_gemini_api, "api": fake_api}), \
                 patch.dict(os.environ, {"GEMINI_API_KEY": "fake-key"}):
                out = asyncio.run(self.srv.generate(ag, "看图说话", "light", "test"))
        finally:
            self.srv.CURRENT_IMAGE.reset(tok)

        self.assertEqual(out, "看到了测试图")
        self.assertEqual(seen, [("gemini_api", "g-flash"), ("api", "m2")])

    def test_commons_raw_preview_download_and_security(self):
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        html_bytes = b"<!doctype html><html><head></head><body><h1>Hi</h1></body></html>"
        synced = [
            {"path": "index.html", "size": len(html_bytes), "content_b64": base64.b64encode(html_bytes).decode("ascii")},
            {"path": "preview.png", "size": len(fake_png), "content_b64": base64.b64encode(fake_png).decode("ascii")},
        ]
        self.srv.habitat.save_workshop_project_files("alpha", "demo", synced, self.srv.DATA_DIR)

        r_html_meta = self.client.get("/api/admin/commons/file", params={"sub": "projects", "path": "alpha/demo/index.html"})
        self.assertEqual(r_html_meta.status_code, 200)
        jm = r_html_meta.json()
        self.assertTrue(jm["is_html"])
        self.assertFalse(jm["is_image"])
        self.assertIn("/api/admin/commons/raw", jm["preview_url"])
        self.assertIn("download=1", jm["download_url"])

        r_png_meta = self.client.get("/api/admin/commons/file", params={"sub": "projects", "path": "alpha/demo/preview.png"})
        self.assertEqual(r_png_meta.status_code, 200)
        jp = r_png_meta.json()
        self.assertTrue(jp["is_image"])
        self.assertIn("/api/admin/commons/raw", jp["image_url"])
        self.assertIn("download=1", jp["download_url"])

        r_raw_html = self.client.get("/api/admin/commons/raw", params={"sub": "projects", "path": "alpha/demo/index.html"})
        self.assertEqual(r_raw_html.status_code, 200)
        self.assertIn("text/html", r_raw_html.headers.get("content-type", ""))
        self.assertIn("sandbox allow-scripts", r_raw_html.headers.get("content-security-policy", ""))
        self.assertEqual(r_raw_html.headers.get("x-content-type-options"), "nosniff")

        r_raw_png = self.client.get("/api/admin/commons/raw", params={"sub": "projects", "path": "alpha/demo/preview.png"})
        self.assertEqual(r_raw_png.status_code, 200)
        self.assertEqual(r_raw_png.headers.get("content-type"), "image/png")

        r_dl = self.client.get("/api/admin/commons/raw", params={"sub": "projects", "path": "alpha/demo/index.html", "download": 1})
        self.assertEqual(r_dl.status_code, 200)
        self.assertIn("attachment", r_dl.headers.get("content-disposition", ""))

        r_bad = self.client.get("/api/admin/commons/raw", params={"sub": "projects", "path": "../escape.txt"})
        self.assertEqual(r_bad.status_code, 400)

    def test_showcase_action_resends_latest_workshop_preview(self):
        import hashlib
        sha = hashlib.sha256(FAKE_JPEG).hexdigest()
        self.srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.srv.image_path(sha).write_bytes(FAKE_JPEG)
        self.srv.habitat.record_discovery_log(
            "alpha",
            self.srv.diary_day(),
            "workshop",
            "做个小看板",
            {"ok": True, "sources": ["instabox-workshop"]},
            self.srv.DATA_DIR,
            trigger="chat",
            image_sha=sha,
        )
        said, acts = self.srv.parse_actions("[晒成果]")
        self.assertEqual(said, "")
        self.assertEqual(acts[0][0], "晒成果")

        calls = []

        async def fake_generate(agent, prompt, tier, topic, web=False, turn=None):
            calls.append(self.srv.CURRENT_IMAGE.get())
            if len(calls) == 1:
                return "[晒成果]"
            return "把刚才做好的看板图发出来啦"

        fake_list = AsyncMock()
        fake_exec = AsyncMock()
        with patch.object(self.srv, "generate", side_effect=fake_generate), \
             patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec):
            reply = asyncio.run(asyncio.wait_for(self.srv.speak(self.srv.AGENTS["alpha"], "group", "light", "发图"), timeout=5))

        self.assertEqual(reply, "把刚才做好的看板图发出来啦")
        fake_list.assert_not_called()
        fake_exec.assert_not_called()
        rows = self.srv.recent("group", 5)
        self.assertTrue(any(f"[图片:{sha}]" in r["text"] for r in rows))


if __name__ == "__main__":
    unittest.main()
