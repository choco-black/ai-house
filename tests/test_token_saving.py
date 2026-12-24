"""Token-saving pass: one cache-friendly prompt layout for every AI, and a lean Claude CLI call."""
import asyncio
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch


class TokenSavingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        shutil.copy(root / "server.py", home)
        for extra in ("world.py", "habitat.py"):
            if (root / extra).exists():
                shutil.copy(root / extra, home)
        cfg = json.loads((root / "config.example.json").read_text(encoding="utf-8"))
        cfg["memory"] = {"enabled": False}
        (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        (home / "static").mkdir()
        spec = importlib.util.spec_from_file_location("house_token_test", home / "server.py")
        self.s = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: self.s}), patch.dict("os.environ", AIHOUSE_CONFIG="config.json"):
            spec.loader.exec_module(self.s)
        self.addCleanup(self.s.db.close)

    def test_stable_text_precedes_clock_for_every_ai(self):
        s = self.s
        for aid in ("claude", "gpt", "qwen", "gemini"):
            p = s.build_prompt(s.AGENTS[aid], "group", [])
            self.assertLess(p.index(s.ACTIONS), p.index("【此刻】"), aid)
            self.assertLess(p.index(s.STYLE), p.index("【此刻】"), aid)
            self.assertEqual(p.count(s.ACTIONS), 1, aid)

    async def test_claude_cli_lean_flags_and_fallback(self):
        s, seen = self.s, []

        def fake(build, timeout, keep_env=False, meta=None, omit_openai_key=False):
            args, _, _ = build(Path("."))
            seen.append(args)
            if "--system-prompt" in args:
                raise RuntimeError("error: unknown option '--strict-mcp-config'")
            return json.dumps({"result": "好", "usage": {"input_tokens": 10, "output_tokens": 2}})

        with patch.object(s, "run_cli", fake):
            text = await s.gen_claude_cli({}, "claude-haiku-5-5", "p", "light", "t")
        self.assertEqual(text, "好")
        self.assertIn("--system-prompt", seen[0]); self.assertIn("--strict-mcp-config", seen[0])
        self.assertNotIn("--system-prompt", seen[1])
        self.assertIn("claude_lean", s._cli_off)


if __name__ == "__main__":
    unittest.main()
