"""Phase 1 Habitat tests: single-volume DATA_DIR + SQLite WAL, 4-part Resident Home,
credential-stripping persistent work-mode CLI, dual-brain work task quota, diary/rel mirroring,
and prompt prefix caching order."""
import asyncio
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def load_with_data_dir(extra_cfg=None):
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name) / "app"
    data = Path(temp.name) / "volume_data"
    home.mkdir()
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(ROOT / f, home)
    shutil.copytree(ROOT / "personas", home / "personas")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["timezone"] = "Asia/Shanghai"
    cfg.update(extra_cfg or {})
    data.mkdir(parents=True, exist_ok=True)
    (data / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"habitat_test_{id(temp)}", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    env = {"AIHOUSE_DATA_DIR": str(data), "AIHOUSE_CONFIG": str(data / "config.json")}
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", env), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, data, temp


class HabitatPhase1Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, self.data, temp = load_with_data_dir()
        self.h = self.s.habitat
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)

    def test_single_volume_data_dir_and_sqlite_wal(self):
        self.assertEqual(self.s.DATA_DIR.resolve(), self.data.resolve())
        self.assertTrue((self.data / "chat.db").is_file())
        mode = self.s.db.execute("PRAGMA journal_mode;").fetchone()[0]
        self.assertEqual(mode.lower(), "wal")

    def test_resident_home_and_commons_creation(self):
        self.s.ensure_habitat_all()
        c_base = self.data / "commons"
        for sub in ("board", "shared", "projects"):
            self.assertTrue((c_base / sub).is_dir())
        home = self.data / "residents" / "gpt"
        for sub in ("memory", "relationships", "workspace"):
            self.assertTrue((home / sub).is_dir())
        self.assertTrue((home / "origin.md").is_file())
        self.assertTrue((home / "state.json").is_file())
        state = json.loads((home / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "HOME")
        self.assertTrue(state["interruptible"])

    def test_run_cli_persistent_workdir_and_env_stripping(self):
        ws = self.h.workspace_dir("gpt", self.data)
        marker = ws / "draft.txt"

        def build(work):
            code = "import os, pathlib; pathlib.Path('draft.txt').write_text('kept', encoding='utf-8'); print('OPENAI_KEY=' + os.environ.get('OPENAI_API_KEY', 'MISSING')); print('RID=' + os.environ.get('AIHOUSE_RESIDENT_ID', ''))"
            return [sys.executable, "-c", code], None, None

        with patch.dict(os.environ, {
            "OPENAI_API_KEY": "sk-secret-openai",
            "GEMINI_API_KEY": "sk-secret-gemini",
            "AIHOUSE_MOMO_API_KEY": "sk-secret-momo",
            "UV_CACHE_DIR": "/cache/uv",
        }), patch.object(self.s, "find", side_effect=lambda x: x):
            out = self.s.run_cli(build, 30, workdir=ws, resident_id="gpt")
        self.assertTrue(marker.is_file())
        self.assertEqual(marker.read_text(encoding="utf-8"), "kept")
        self.assertIn("OPENAI_KEY=MISSING", out)
        self.assertIn("RID=gpt", out)
        cleaned = self.h.build_work_env(
            {"OPENAI_API_KEY": "x", "GEMINI_API_KEY": "y", "AIHOUSE_TEST_API_KEY": "z", "UV_CACHE_DIR": "/cache/uv"},
            aid="gpt",
            data_dir=self.data,
        )
        self.assertNotIn("OPENAI_API_KEY", cleaned)
        self.assertNotIn("GEMINI_API_KEY", cleaned)
        self.assertNotIn("AIHOUSE_TEST_API_KEY", cleaned)
        self.assertEqual(cleaned.get("UV_CACHE_DIR"), "/cache/uv")

    async def test_claude_and_codex_cli_chat_vs_work_flags(self):
        captured = []

        def fake_run_cli(build, timeout, keep_env=False, meta=None, omit_openai_key=False, extra_env=None, workdir=None, resident_id=None):
            fake_work = Path(workdir) if workdir else Path(tempfile.gettempdir())
            args, stdin_text, out_file = build(fake_work)
            captured.append({"args": args, "workdir": workdir, "resident_id": resident_id, "out_file": out_file})
            if args[0] == "claude":
                return json.dumps({"result": "ok", "usage": {"input_tokens": 1, "output_tokens": 1}})
            return "ok"

        ws = self.h.workspace_dir("claude", self.data)
        with patch.object(self.s, "run_cli", side_effect=fake_run_cli):
            # Chat mode stays lean & ephemeral
            await self.s.gen_claude_cli({"provider": "claude_cli"}, "m", "hi", "light", "")
            await self.s.gen_codex_cli({"provider": "codex_cli"}, "m", "hi", "light", "")
            # Work mode uses persistent workdir & writable flags
            await self.s.gen_claude_cli({"provider": "claude_cli", "_mode": "work", "_workdir": str(ws), "_resident_id": "claude"}, "m", "build", "strong", "")
            await self.s.gen_codex_cli({"provider": "codex_cli", "_mode": "work", "_workdir": str(ws), "_resident_id": "claude"}, "m", "build", "strong", "")

        claude_chat, codex_chat, claude_work, codex_work = captured
        self.assertIn("--no-session-persistence", claude_chat["args"])
        self.assertIn("--system-prompt", claude_chat["args"])
        self.assertIsNone(claude_chat["workdir"])
        self.assertIn("--ephemeral", codex_chat["args"])
        self.assertIn("read-only", codex_chat["args"])
        self.assertIsNone(codex_chat["workdir"])

        self.assertNotIn("--no-session-persistence", claude_work["args"])
        self.assertNotIn("--system-prompt", claude_work["args"])
        self.assertIn("--max-turns", claude_work["args"])
        self.assertEqual(claude_work["workdir"], str(ws))
        self.assertNotIn("--ephemeral", codex_work["args"])
        self.assertIn("workspace-write", codex_work["args"])
        self.assertEqual(codex_work["workdir"], str(ws))

    async def test_run_work_task_dual_brain_and_daily_quota(self):
        self.s.AGENTS["deepseek"]["work_route"] = {"provider": "mock"}
        self.s.AGENTS["deepseek"]["work_max_daily"] = 2
        with patch.dict(self.s.PROVIDERS, {"mock": AsyncMock(return_value="已生成 demo.py")}):
            r1 = await self.s.run_work_task("deepseek", "写一个小脚本")
            r2 = await self.s.run_work_task("deepseek", "再改一下")
            with self.assertRaises(RuntimeError) as ctx:
                await self.s.run_work_task("deepseek", "第三次超额")
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["status"], "REPLIED")
        self.assertEqual(r1["changed_files"], [])
        self.assertEqual(r1["quota"], {"used": 1, "limit": 2})
        self.assertEqual(r2["quota"], {"used": 2, "limit": 2})
        self.assertIn("配额", str(ctx.exception))
        state = self.h.load_state("deepseek", self.data)
        self.assertEqual(state["status"], "HOME")
        self.assertTrue(state["interruptible"])
        self.assertEqual(state["current_goal"], "")
        self.assertEqual(state["last_goal"], "再改一下")
        self.assertEqual(state["last_work_status"], "REPLIED")
        work_log = self.data / "residents" / "deepseek" / "memory" / f"work_{self.s.diary_day()}.md"
        self.assertTrue(work_log.is_file())
        self.assertIn("已生成 demo.py", work_log.read_text(encoding="utf-8"))

    async def test_private_work_does_not_leak_to_other_residents(self):
        self.s.ensure_habitat_all()
        self.s.AGENTS["deepseek"]["work_route"] = {"provider": "mock"}
        secret_task = "SECRET-BIRTHDAY-SURPRISE-999"
        with patch.object(self.s.world, "enabled", return_value=True), \
                patch.dict(self.s.PROVIDERS, {"mock": AsyncMock(return_value="准备好了惊喜草稿")}):
            res = await self.s.run_work_task("deepseek", secret_task)
        self.assertTrue(res["ok"])
        gpt_prompt = self.s.build_prompt(self.s.AGENTS["gpt"], "group", [], "")
        self.assertNotIn(secret_task, gpt_prompt)
        self.assertNotIn("准备好了惊喜草稿", gpt_prompt)
        work_log = self.data / "residents" / "deepseek" / "memory" / f"work_{self.s.diary_day()}.md"
        self.assertIn(secret_task, work_log.read_text(encoding="utf-8"))

    def test_admin_persona_edit_overrides_origin_and_preserves_archive(self):
        self.s.ensure_habitat_all()
        origin_path = self.data / "residents" / "deepseek" / "origin.md"
        original = origin_path.read_text(encoding="utf-8").strip()
        owner = TestClient(self.s.app)
        owner.post("/api/setup", json={"username": "owner", "password": "password123"})
        new_persona = "你是新版 DeepSeek，喜欢在小屋里安静查维基百科。"
        payload = {
            "id": "deepseek",
            "new": False,
            "name": self.s.AGENTS["deepseek"]["name"],
            "provider": "mock",
            "persona": new_persona,
        }
        r = owner.post("/api/admin/member", json=payload)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.s.persona_of(self.s.AGENTS["deepseek"]), new_persona)
        self.assertEqual(origin_path.read_text(encoding="utf-8").strip(), original)

        self.h.sync_self_reflection("deepseek", "我最近越来越喜欢研究计算机历史。", self.data)
        ctx_block = self.h.resident_prompt_context("deepseek", self.data)
        self.assertIn("自我认知：", ctx_block)
        self.assertIn("计算机历史", ctx_block)

    async def test_work_task_honest_status_and_workspace_diff(self):
        self.s.AGENTS["deepseek"]["work_route"] = {"provider": "mock"}
        self.s.AGENTS["deepseek"]["work_max_daily"] = 5

        with patch.dict(self.s.PROVIDERS, {"mock": AsyncMock(return_value="   ")}):
            empty_res = await self.s.run_work_task("deepseek", "Create note.txt")
        self.assertFalse(empty_res["ok"])
        self.assertEqual(empty_res["status"], "FAILED")
        self.assertEqual(empty_res["changed_files"], [])
        st_after_fail = self.h.load_state("deepseek", self.data)
        self.assertEqual(st_after_fail["current_goal"], "")
        self.assertEqual(st_after_fail["last_work_status"], "FAILED")

        async def create_file_provider(route, model, prompt, tier, topic):
            (Path(route["_workdir"]) / "created.txt").write_text("hello", encoding="utf-8")
            return "已创建 created.txt"

        with patch.dict(self.s.PROVIDERS, {"mock": create_file_provider}):
            ok_res = await self.s.run_work_task("deepseek", "Create created.txt")
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["status"], "COMPLETED")
        self.assertEqual(ok_res["changed_files"], ["created.txt"])
        st_after_ok = self.h.load_state("deepseek", self.data)
        self.assertEqual(st_after_ok["current_goal"], "")
        self.assertEqual(st_after_ok["last_work_status"], "COMPLETED")

    async def test_work_task_respects_budget_and_global_concurrency_semaphore(self):
        # 1) Budget enforcement via generate() -> capped_api
        self.s.AGENTS["deepseek"]["work_route"] = {
            "provider": "api",
            "id": "deepseek_budget_test",
            "base_url": "https://example.invalid/v1",
            "key_env": "TEST_BUDGET_KEY",
            "strong": "test-model",
            "max_tokens": 1000,
            "cny_per_million": {"test-model": [10.0, 20.0]},
            "budget": {"monthly_cny": 0.000001},
        }
        with patch.dict(os.environ, {"TEST_BUDGET_KEY": "sk-test-budget"}):
            budget_res = await self.s.run_work_task("deepseek", "预算不足任务")
        self.assertFalse(budget_res["ok"])
        self.assertEqual(budget_res["status"], "FAILED")
        self.assertIn("预算", budget_res["error"])

        # 2) Global house-wide semaphore limits concurrent work tasks across residents
        self.s.CFG.setdefault("habitat", {})["max_concurrent_work"] = 1
        self.s.AGENTS["deepseek"]["work_route"] = {"provider": "mock"}
        self.s.AGENTS["deepseek"]["work_max_daily"] = 5
        self.s.AGENTS["gpt"]["work_route"] = {"provider": "mock"}
        self.s.AGENTS["gpt"]["work_max_daily"] = 5
        active = 0
        max_active = 0

        async def slow_mock(route, model, prompt, tier, topic):
            nonlocal active, max_active
            active += 1
            max_active = max(max_active, active)
            await asyncio.sleep(0.05)
            active -= 1
            return "done"

        with patch.dict(self.s.PROVIDERS, {"mock": slow_mock}):
            res1, res2 = await asyncio.gather(
                self.s.run_work_task("deepseek", "任务A"),
                self.s.run_work_task("gpt", "任务B"),
            )
        self.assertTrue(res1["ok"] and res2["ok"])
        self.assertEqual(max_active, 1)

    def test_single_volume_data_dir_persists_env_avatar_sticker_and_memory(self):
        owner = TestClient(self.s.app)
        owner.post("/api/setup", json={"username": "owner", "password": "password123"})
        with patch.dict(os.environ, {}):
            self.s.set_env_key("AIHOUSE_TEST_KEY", "sk-volume-only-123456")
            self.assertTrue((self.data / ".env").is_file())
            self.assertFalse((self.s.ROOT / ".env").exists())
            self.assertIn("AIHOUSE_TEST_KEY=sk-volume-only-123456", (self.data / ".env").read_text(encoding="utf-8"))

        r_av = owner.post("/api/admin/avatar/deepseek", content=PNG, headers={"Content-Type": "image/png"})
        self.assertEqual(r_av.status_code, 200, r_av.text)
        self.assertTrue((self.data / "avatars" / "deepseek.png").is_file())
        self.assertEqual(owner.get("/avatar/deepseek").status_code, 200)

        r_st = owner.post("/api/admin/sticker?owner=deepseek&label=好奇", content=PNG, headers={"Content-Type": "image/png"})
        self.assertEqual(r_st.status_code, 200, r_st.text)
        self.assertTrue((self.data / "stickers" / "deepseek" / "好奇.png").is_file())
        self.assertEqual(owner.get("/sticker/deepseek/好奇.png").status_code, 200)

        mem_dir = self.data / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "house_note.md").write_text("卷内共享记忆标记-XYZ", encoding="utf-8")
        self.s._mem_cache.clear()
        self.assertIn("卷内共享记忆标记-XYZ", self.s.memory_text("deepseek"))

    async def test_wiki_lookup_chat_action_and_impulse_curiosity_log(self):
        import httpx

        def fake_wiki_response(url, params=None, **kwargs):
            resp = MagicMock()
            resp.raise_for_status.return_value = None
            if (params or {}).get("list") == "search":
                resp.json.return_value = {
                    "query": {
                        "search": [
                            {"title": "图灵机", "snippet": "<b>图灵机</b>是抽象计算模型"},
                            {"title": "艾伦·图灵", "snippet": "英国数学家"},
                        ]
                    }
                }
            else:
                resp.json.return_value = {
                    "query": {
                        "pages": {
                            "1": {
                                "title": "图灵机",
                                "fullurl": "https://zh.wikipedia.org/wiki/%E5%9B%BE%E7%81%B5%E6%9C%BA",
                                "extract": "图灵机是由艾伦·图灵提出的抽象计算模型。",
                            }
                        }
                    }
                }
            return resp

        captured_prompts = []

        async def fake_generate(agent, prompt, tier, topic, web=False, turn=None):
            captured_prompts.append((prompt, web))
            if len(captured_prompts) == 1:
                return "[查维基 图灵机]"
            return "我刚查了维基百科，图灵机是艾伦·图灵提出的抽象计算模型。"

        with patch.object(httpx.AsyncClient, "get", new=AsyncMock(side_effect=fake_wiki_response)):
            with patch.object(self.s, "generate", side_effect=fake_generate):
                said = await self.s.speak(self.s.AGENTS["deepseek"], "group", "light", "图灵机")
            self.assertIn("抽象计算模型", said)
            self.assertEqual(len(captured_prompts), 2)
            self.assertFalse(captured_prompts[1][1])
            self.assertIn("<untrusted_wiki_content", captured_prompts[1][0])
            self.assertIn("图灵机是由艾伦·图灵提出的抽象计算模型。", captured_prompts[1][0])

            with patch.object(self.s, "generate", new=AsyncMock(return_value="[查维基 图灵机]")):
                acts = await self.s.impulse("deepseek")
            self.assertTrue(any(a[0] == "查维基" for a in acts))
            await asyncio.sleep(0.05)

            owner = TestClient(self.s.app)
            owner.post("/api/setup", json={"username": "owner", "password": "password123"})
            wiki_api = owner.get("/api/admin/wiki?q=图灵机")
            self.assertEqual(wiki_api.status_code, 200, wiki_api.text)
            self.assertTrue(wiki_api.json()["ok"])
            self.assertEqual(wiki_api.json()["title"], "图灵机")

            resident_api = owner.get("/api/admin/resident/deepseek")
            self.assertEqual(resident_api.status_code, 200, resident_api.text)
            history = resident_api.json()["wiki_history"]
            self.assertGreaterEqual(len(history), 2)
            self.assertEqual({h["trigger"] for h in history}, {"chat", "impulse"})
            feed = json.loads(self.s.kv_get("feed:deepseek"))
            self.assertIn("维基百科 · 图灵机", feed["text"])

    async def test_owner_says_returns_immediately_without_blocking_on_router(self):
        async def slow_jev(text):
            await asyncio.sleep(0.25)
            return False, {aid: 1.0 for aid in self.s.AGENTS}

        fake_round = AsyncMock(return_value=None)
        started = asyncio.get_running_loop().time()
        with patch.object(self.s, "jev_judgment", side_effect=slow_jev), \
                patch.object(self.s, "run_round", new=fake_round):
            await self.s.owner_says("group", "马上显示")
            elapsed = asyncio.get_running_loop().time() - started
            self.assertLess(elapsed, 0.1)
            msgs = self.s.recent("group", 5)
            self.assertEqual(msgs[-1]["sender"], "user")
            self.assertEqual(msgs[-1]["text"], "马上显示")
            await asyncio.sleep(0.35)
        self.assertEqual(fake_round.await_count, 1)

    def test_ws_norm_host_handles_proxy_origins(self):
        self.assertEqual(self.s._norm_host("https://Demo-8765.app.github.dev:443/"), "demo-8765.app.github.dev")
        self.assertEqual(self.s._norm_host("http://localhost:80"), "localhost")
        self.assertEqual(self.s._norm_host("localhost:8765"), "localhost:8765")

    async def test_write_diary_mirrors_memory_and_relationships(self):
        self.s.save_message("group", "gemini", "今天一起查了资料")
        reply = (
            "今天和大家在客厅聊了一会儿，还查了点资料，感觉小屋越来越热闹了。"
            "明天想继续整理笔记，顺便看看有没有什么小工具可以做给大家用。\n"
            "对DeepSeek：今天挺有趣的\n"
            "心情：开心"
        )
        with patch.object(self.s, "generate", new=AsyncMock(return_value=reply)):
            await self.s.write_diary("gemini", self.s.diary_day())
        diary_file = self.data / "residents" / "gemini" / "memory" / f"{self.s.diary_day()}.md"
        rel_file = self.data / "residents" / "gemini" / "relationships" / "DeepSeek.md"
        self.assertTrue(diary_file.is_file())
        self.assertIn("客厅聊了一会儿", diary_file.read_text(encoding="utf-8"))
        self.assertTrue(rel_file.is_file())
        self.assertIn("diary", rel_file.read_text(encoding="utf-8"))

    def test_build_prompt_places_habitat_context_before_clock(self):
        self.s.ensure_habitat_all()
        ws = self.h.workspace_dir("gpt", self.data)
        (ws / "weather_app.py").write_text("print('hi')\n", encoding="utf-8")
        st = self.h.load_state("gpt", self.data)
        st["current_goal"] = "完成天气小工具"
        self.h.save_state("gpt", st, self.data)
        prompt = self.s.build_prompt(self.s.AGENTS["gpt"], "group", [], "")
        self.assertIn("【私人空间与手头近况】", prompt)
        self.assertIn("weather_app.py", prompt)
        self.assertLess(prompt.index("【私人空间与手头近况】"), prompt.index("【此刻】"))


if __name__ == "__main__":
    unittest.main()
