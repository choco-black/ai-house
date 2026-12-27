"""Tests for ready-only scheduling, diary retry cooldown, CLI semaphore, custom headers, Gemini pricing, and opencode_cli."""
import asyncio
import importlib.util
import json
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]


def load():
    temp = tempfile.TemporaryDirectory()
    tmp = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copyfile(ROOT / f, tmp / f)
    shutil.copytree(ROOT / "personas", tmp / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["timezone"] = "Asia/Shanghai"
    (tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (tmp / "static").mkdir()
    spec = importlib.util.spec_from_file_location("aihouse_ready_headers", tmp / "server.py")
    server = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(tmp))
    try:
        with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", {"AIHOUSE_CONFIG": "config.json"}):
            spec.loader.exec_module(server)
    finally:
        sys.path.remove(str(tmp))
    return server, temp


class ReadyAndHeadersTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, self.temp = load()
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.s.db.close)

    async def test_plan_round_filters_unready_but_keeps_explicit_mention(self):
        s = self.s
        with patch.object(s, "can_talk", side_effect=lambda a: a["id"] in ("deepseek", "gpt")), \
             patch.object(s, "asleep", return_value=False):
            order, _ = await s.plan_round("@all 大家出来聊聊")
            self.assertEqual(set(order), {"deepseek", "gpt"})

            order2, _ = await s.plan_round("有人在吗")
            self.assertTrue(order2)
            self.assertTrue(set(order2).issubset({"deepseek", "gpt"}))

            order3, _ = await s.plan_round("@Claude 你在吗")
            self.assertIn("claude", order3)

    async def test_maybe_event_and_start_talk_skip_unready(self):
        s = self.s
        s.last_event = 0
        s.CFG["autonomy"].update(enabled=True, max_events_per_day=10, min_gap_minutes=0, chance_per_tick=1.0, dm_share=1.0)
        s.kv_set("ai_group_kickoff", "1")
        with patch.object(s, "can_talk", side_effect=lambda a: a["id"] == "deepseek"), \
             patch.object(s, "asleep", return_value=False), \
             patch.object(s, "start_talk", new=AsyncMock()) as mocked:
            await s.maybe_event()
            await asyncio.sleep(0)
            mocked.assert_called_once()
            self.assertEqual(mocked.call_args[0][1], "deepseek")

        with patch.object(s, "can_talk", return_value=False), \
             patch.object(s, "speak", new=AsyncMock()) as mocked_speak:
            await s.start_talk("group", "grok", "hi", 1)
            mocked_speak.assert_not_called()

    async def test_world_impulse_and_skip_unready_life(self):
        s = self.s
        w = s.world
        w._impulse_at[0] = 0
        s.CFG["world"].update(impulses=True, impulse_gap_minutes=0, impulse_chance=1.0, skip_unready_life=False)
        with patch.object(s, "can_talk", side_effect=lambda a: a["id"] == "gpt"), \
             patch.object(s, "asleep", return_value=False), \
             patch.object(s, "impulse", new=AsyncMock()) as mocked_imp:
            await w.maybe_impulse()
            await asyncio.sleep(0)
            mocked_imp.assert_called_once_with("gpt")

        # default False keeps all awake residents in at_home()
        with patch.object(s, "can_talk", side_effect=lambda a: a["id"] == "gpt"), \
             patch.object(s, "asleep", return_value=False):
            self.assertGreater(len(w.at_home()), 1)
            s.CFG["world"]["skip_unready_life"] = True
            self.assertEqual(w.at_home(), ["gpt"])

    async def test_diary_retries_with_cooldown_before_marking_failed(self):
        s = self.s
        s.CFG["diary"] = True
        night = datetime(2026, 12, 27, 23, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
        day = "2026-12-27"
        with patch.object(s, "house_now", return_value=night), \
             patch.object(s, "can_talk", side_effect=lambda a: a["id"] == "gpt"), \
             patch.object(s, "asleep", side_effect=lambda aid, now=None: aid == "gpt"), \
             patch.object(s, "write_diary", new=AsyncMock(side_effect=RuntimeError("rate limit"))):
            await s.maybe_diaries()
            await asyncio.sleep(0)
            self.assertEqual(s.kv_get(f"diary:gpt:{day}"), "")
            err1 = s.kv_get(f"diaryerr:gpt:{day}")
            self.assertTrue(err1.startswith("1|"))

            # Within cooldown: should not retry yet
            s.kv_set(f"diaryerr:gpt:{day}", f"1|{time.time():.0f}")
            await s.maybe_diaries()
            await asyncio.sleep(0)
            self.assertTrue(s.kv_get(f"diaryerr:gpt:{day}").startswith("1|"))

            # After 2 failures with cooldown expired, 3rd failure marks diary failed
            s.kv_set(f"diaryerr:gpt:{day}", f"2|{time.time() - 2000:.0f}")
            await s.maybe_diaries()
            await asyncio.sleep(0)
            self.assertEqual(s.kv_get(f"diary:gpt:{day}"), "failed")

    async def test_cli_semaphore_limits_concurrency(self):
        s = self.s
        s.CFG.setdefault("habitat", {})["max_concurrent_cli"] = 2
        active = 0
        peak = 0

        def fake_cli(*_args, **_kwargs):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            time.sleep(0.05)
            active -= 1
            return "ok"

        with patch.object(s, "run_cli", side_effect=fake_cli):
            res = await asyncio.gather(*(s.run_cli_async(None, 5) for _ in range(5)))
        self.assertEqual(res, ["ok"] * 5)
        self.assertLessEqual(peak, 2)

    async def test_custom_and_session_headers_in_gen_api(self):
        s = self.s
        tok = s.CURRENT_CHANNEL.set("ai:deepseek:gpt")
        try:
            route = {
                "_route_id": "cmdcode",
                "id": "gpt",
                "provider": "api",
                "base_url": "https://example.invalid/v1",
                "key_env": "",
                "session_header": "CommandCode-Session-Id",
                "extra_headers": {
                    "X-Agent": "{agent}",
                    "X-Session-Copy": "{session_id}",
                    "Host": "evil.invalid",
                },
            }
            hdrs = s.build_extra_headers(route)
            self.assertIn("CommandCode-Session-Id", hdrs)
            self.assertTrue(hdrs["CommandCode-Session-Id"].startswith("aihouse-cmdcode-ai-deepseek-gpt-"))
            self.assertEqual(hdrs["X-Agent"], "gpt")
            self.assertEqual(hdrs["X-Session-Copy"], hdrs["CommandCode-Session-Id"])
            self.assertNotIn("Host", hdrs)

            captured = {}

            async def fake_post(url, headers=None, json=None):
                captured["headers"] = dict(headers or {})
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {"choices": [{"message": {"content": "hello"}}], "usage": {}}
                return resp

            mock_client = MagicMock()
            mock_client.__aenter__ = AsyncMock(return_value=mock_client)
            mock_client.__aexit__ = AsyncMock(return_value=None)
            mock_client.post = fake_post
            with patch.object(s.httpx, "AsyncClient", return_value=mock_client):
                text = await s.gen_api(route, "test-model", "hi", "light", "")
            self.assertEqual(text, "hello")
            self.assertEqual(captured["headers"]["CommandCode-Session-Id"], hdrs["CommandCode-Session-Id"])
        finally:
            s.CURRENT_CHANNEL.reset(tok)

    def test_gemini_default_2026_prices_and_free_tier(self):
        s = self.s
        with patch.object(s, "house_now", return_value=datetime(2026, 12, 27, 12, 0, tzinfo=ZoneInfo("Asia/Shanghai"))):
            p_lite = s.gemini_price({}, "gemini-3.5-flash-lite")
            self.assertEqual((p_lite["in"], p_lite["out"]), (0.30, 2.50))
            p_flash = s.gemini_price({}, "gemini-3.8-flash")
            self.assertEqual((p_flash["in"], p_flash["out"]), (0.75, 3.75))
            p_hyd = s.gemini_price({}, "gemini-4-hydrogen")
            self.assertEqual((p_hyd["in"], p_hyd["out"]), (1.50, 7.50))
            p_free = s.gemini_price({"free_tier": True}, "gemini-3.5-flash-lite")
            self.assertEqual((p_free["in"], p_free["out"]), (0.0, 0.0))

    async def test_opencode_cli_registered_and_parses_jsonl(self):
        s = self.s
        self.assertIn("opencode_cli", s.PROVIDERS)
        self.assertEqual(s.CLI_BINARIES["opencode_cli"], "opencode")
        self.assertIn("opencode_cli", s.PROVIDER_NAMES)
        jsonl = "\n".join([
            json.dumps({"type": "step_start", "part": {"type": "step-start"}}),
            json.dumps({"type": "text", "part": {"text": "你好，"}}),
            json.dumps({"type": "text", "part": {"text": "我是 OpenCode。"}}),
        ])
        with patch.object(s, "run_cli_async", new=AsyncMock(return_value=jsonl)):
            out = await s.gen_opencode_cli({"provider": "opencode_cli"}, "openai/gpt-6-luna", "hi", "light", "")
        self.assertEqual(out, "你好，我是 OpenCode。")


if __name__ == "__main__":
    unittest.main()
