"""Phase 1 Habitat tests: single-volume DATA_DIR + SQLite WAL, 4-part Resident Home,
credential-stripping persistent work-mode CLI, dual-brain work task quota, diary/rel mirroring,
and prompt prefix caching order."""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]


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
        with patch.object(self.s, "generate", new=AsyncMock(return_value="done")), \
                patch.dict(self.s.PROVIDERS, {"mock": AsyncMock(return_value="已生成 demo.py")}):
            r1 = await self.s.run_work_task("deepseek", "写一个小脚本")
            r2 = await self.s.run_work_task("deepseek", "再改一下")
            with self.assertRaises(RuntimeError) as ctx:
                await self.s.run_work_task("deepseek", "第三次超额")
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["quota"], {"used": 1, "limit": 2})
        self.assertEqual(r2["quota"], {"used": 2, "limit": 2})
        self.assertIn("配额", str(ctx.exception))
        state = self.h.load_state("deepseek", self.data)
        self.assertEqual(state["status"], "HOME")
        self.assertTrue(state["interruptible"])
        work_log = self.data / "residents" / "deepseek" / "memory" / f"work_{self.s.diary_day()}.md"
        self.assertTrue(work_log.is_file())
        self.assertIn("已生成 demo.py", work_log.read_text(encoding="utf-8"))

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
