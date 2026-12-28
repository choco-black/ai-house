"""Stability & failover tests: pooled route-ID fallbacks, multi-model 429 handling,
quota circuit breaker cooldown, system_models primary+backup, cooldown clear API,
member fallback_routes preservation, and diary length/cooldown fixes."""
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
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


def load_isolated():
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(ROOT / f, home)
    shutil.copytree(ROOT / "personas", home / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["timezone"] = "Asia/Shanghai"
    cfg["agents"] = cfg["agents"][:3]
    cfg["shared_rooms"], cfg["close_groups"] = [], {"groups": []}
    for a in cfg["agents"]:
        a["provider"] = "mock"
    cfg["autonomy"]["enabled"] = False
    (home / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    spec = importlib.util.spec_from_file_location(f"stability_test_{id(temp)}", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    env = {"AIHOUSE_CONFIG": "config.json", "AIHOUSE_DATA_DIR": str(home / "data")}
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", env), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, temp, home


class StabilityFailoverTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp, self.home = load_isolated()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.env = patch.dict("os.environ", {})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.owner = TestClient(self.s.app)
        self.owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        self.s.ensure_ai_group()
        self.s.refresh_house()

    async def test_pooled_route_id_fallback_preserves_identity(self):
        s = self.s
        s.CFG.setdefault("routes", {})["backup_route"] = {
            "name": "Backup Name Should Not Leak",
            "provider": "mock",
            "model": "backup-model",
            "capabilities": ["text"],
        }
        agent = dict(s.AGENTS["gpt"])
        agent.update(provider="api", base_url="https://primary.invalid/v1", key_env="", light="primary-m",
                     fallbacks=["backup_route"])
        seen = []

        async def fake_api(route, model, prompt, tier, topic):
            seen.append((route["id"], route["name"], model))
            raise RuntimeError("boom primary")

        async def fake_mock(route, model, prompt, tier, topic):
            seen.append((route["id"], route["name"], model))
            return "来自备用线路的回复"

        with patch.dict(s.PROVIDERS, {"api": fake_api, "mock": fake_mock}):
            text = await s.generate(agent, "hello", "light", "")
        self.assertEqual(text, "来自备用线路的回复")
        self.assertEqual(seen[0], ("gpt", "GPT", "primary-m"))
        self.assertEqual(seen[1], ("gpt", "GPT", "backup-model"))

    async def test_multi_model_route_429_tries_second_model_before_cooldown(self):
        s = self.s
        s.CFG.setdefault("routes", {})["gemini_pool"] = {
            "name": "Gemini Pool",
            "provider": "api",
            "base_url": "https://gemini.invalid/v1",
            "key_env": "",
            "light": ["m1", "m2"],
        }
        s.CFG["routes"]["gemini_backup"] = {
            "name": "Gemini Backup",
            "provider": "mock",
            "model": "backup-gem",
        }
        agent = dict(s.AGENTS["claude"])
        agent["slots"] = {"chat": "gemini_pool"}
        agent["fallbacks"] = ["gemini_backup"]
        resolved = s.resolve_slot_agent(agent, "chat")
        tried = []

        async def fake_api_partial(route, model, prompt, tier, topic):
            tried.append(model)
            if model == "m1":
                raise RuntimeError("HTTP 429 rate limit exceeded")
            return "m2 succeeded"

        with patch.dict(s.PROVIDERS, {"api": fake_api_partial}):
            out = await s.generate(resolved, "hi", "light", "")
        self.assertEqual(out, "m2 succeeded")
        self.assertEqual(tried, ["m1", "m2"])
        self.assertIsNone(s.get_route_cooldown({"_route_id": "gemini_pool"}))

        # Now fail BOTH m1 and m2 with 429 -> should cool gemini_pool and fail over to gemini_backup
        async def fake_api_all_429(route, model, prompt, tier, topic):
            raise RuntimeError("HTTP 429 too many requests")

        with patch.dict(s.PROVIDERS, {"api": fake_api_all_429}):
            out2 = await s.generate(resolved, "hi", "light", "")
        self.assertTrue(out2)
        cd = s.get_route_cooldown({"_route_id": "gemini_pool"})
        self.assertIsNotNone(cd)
        self.assertEqual(cd["kind"], "rate_limit")

    async def test_codex_usage_limit_triggers_cooldown_and_skips_chat_and_diary(self):
        s = self.s
        s.CFG.setdefault("routes", {})["codex_main"] = {
            "name": "Codex Main",
            "provider": "codex_cli",
            "model": "gpt-6-luna",
        }
        s.AGENTS["gpt"]["slots"] = {"chat": "codex_main"}
        s.AGENTS["gpt"]["fallbacks"] = []
        resolved = s.resolve_slot_agent(s.AGENTS["gpt"], "chat")

        async def fake_codex(route, model, prompt, tier, topic):
            raise RuntimeError("try again at 10:04 PM.\nERROR: You've hit your usage limit.")

        with patch.object(s, "find", return_value="/usr/bin/codex"), \
             patch.dict(s.PROVIDERS, {"codex_cli": fake_codex}):
            with self.assertRaises(RuntimeError):
                await s.generate(resolved, "hi", "light", "")

            h = s.route_health(resolved, agent_id="gpt")
            self.assertFalse(h["ready"])
            self.assertTrue(h["cooling_down"])
            self.assertFalse(s.can_talk(s.AGENTS["gpt"]))

            # Adding a healthy fallback restores can_talk()
            s.CFG["routes"]["gpt_fb"] = {"name": "GPT FB", "provider": "mock", "model": "gpt-fb"}
            s.AGENTS["gpt"]["fallbacks"] = ["gpt_fb"]
            self.assertTrue(s.can_talk(s.AGENTS["gpt"]))

            # Remove fallback -> plan_round & maybe_diaries skip cooled resident without failing diary
            s.AGENTS["gpt"]["fallbacks"] = []
            with patch.object(s, "asleep", return_value=False):
                order, _ = await s.plan_round("大家聊聊", members=["gpt", "deepseek"])
                self.assertNotIn("gpt", order)

            night = datetime(2026, 12, 28, 23, 0, tzinfo=ZoneInfo("Asia/Shanghai"))
            s.CFG["diary"] = True
            with patch.object(s, "house_now", return_value=night), \
                 patch.object(s, "asleep", side_effect=lambda aid, now=None: aid == "gpt"), \
                 patch.object(s, "write_diary", new=AsyncMock()) as mocked_diary:
                await s.maybe_diaries()
                await asyncio.sleep(0)
                mocked_diary.assert_not_called()
            self.assertEqual(s.kv_get("diary:gpt:2026-12-28"), "")

    def test_cooldown_clear_and_route_test_clear_cooldown(self):
        s = self.s
        s.CFG.setdefault("routes", {})["r_cool"] = {
            "name": "Cool Route",
            "provider": "mock",
            "model": "mock-m",
        }
        s.set_route_cooldown({"_route_id": "r_cool"}, 1800, "触发额度/用量上限", kind="quota")
        self.assertTrue(s.route_health({"provider": "mock", "_route_id": "r_cool"})["cooling_down"])

        r = self.owner.post("/api/admin/route/r_cool/test", json={"mode": "chat"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()["ok"])
        self.assertFalse(s.route_health({"provider": "mock", "_route_id": "r_cool"})["cooling_down"])

        s.set_route_cooldown({"_route_id": "r_cool"}, 1800, "触发限流 (429)", kind="rate_limit")
        c = self.owner.post("/api/admin/cooldown/clear", json={"route_id": "r_cool"})
        self.assertEqual(c.status_code, 200, c.text)
        self.assertFalse(s.route_health({"provider": "mock", "_route_id": "r_cool"})["cooling_down"])

    async def test_system_models_primary_and_fallback_and_delete_guard(self):
        s = self.s
        self.owner.post("/api/admin/route", json={
            "id": "sys_p", "name": "Sys Primary", "provider": "api",
            "base_url": "https://bad-sys.invalid/v1", "key_env": "", "model": "bad-m",
        })
        self.owner.post("/api/admin/route", json={
            "id": "sys_b", "name": "Sys Backup", "provider": "mock", "model": "ok-m",
        })
        sr = self.owner.post("/api/admin/system_models", json={"summarizer": ["sys_p", "sys_b"]})
        self.assertEqual(sr.status_code, 200, sr.text)
        self.assertEqual(sr.json()["system_models"]["summarizer"], ["sys_p", "sys_b"])

        helper = s.helper_agent("summarizer")

        async def fail_api(route, model, prompt, tier, topic):
            raise RuntimeError("primary down")

        async def ok_mock(route, model, prompt, tier, topic):
            return "backup summary"

        with patch.dict(s.PROVIDERS, {"api": fail_api, "mock": ok_mock}):
            res = await s.generate(helper, "summarize", "light", "")
        self.assertEqual(res, "backup summary")

        # Delete guard catches backup inside list
        self.assertEqual(self.owner.post("/api/admin/route/sys_b/delete", json={}).status_code, 400)
        dr = self.owner.post("/api/admin/route/sys_b/delete", json={"force": True})
        self.assertEqual(dr.status_code, 200, dr.text)
        # Single remaining ref simplifies back to string
        self.assertEqual(s.CFG["system_models"]["summarizer"], "sys_p")

    def test_member_fallback_routes_save_and_preserve_inline_dicts(self):
        s = self.s
        self.owner.post("/api/admin/route", json={"id": "fb_one", "name": "FB1", "provider": "mock", "model": "m1"})
        inline = {"provider": "mock", "model": "inline-m"}
        s.AGENTS["deepseek"]["fallbacks"] = [inline]
        s.CFG["agents"][2]["fallbacks"] = [inline]

        r = self.owner.post("/api/admin/member", json={
            "id": "deepseek", "new": False, "name": "DeepSeek", "emoji": "🐋", "color": "#3f66c8",
            "provider": "mock", "persona": "测试备用线路。", "sleep": [3, 10],
            "habits": {"working": 2, "gaming": 1, "relaxing": 2, "exercising": 0.5},
            "fallback_routes": ["fb_one"],
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(s.AGENTS["deepseek"]["fallbacks"], ["fb_one", inline])
        self.assertEqual(r.json()["member"]["fallback_routes"], ["fb_one"])

        # Saving without fallback_routes preserves existing fallbacks
        r2 = self.owner.post("/api/admin/member", json={
            "id": "deepseek", "new": False, "name": "DeepSeek", "emoji": "🐋", "color": "#3f66c8",
            "provider": "mock", "persona": "再次保存。", "sleep": [3, 10],
            "habits": {"working": 2, "gaming": 1, "relaxing": 2, "exercising": 0.5},
        })
        self.assertEqual(r2.status_code, 200, r2.text)
        self.assertEqual(s.AGENTS["deepseek"]["fallbacks"], ["fb_one", inline])

    async def test_write_diary_accepts_terse_entry_and_rejects_meta_preamble(self):
        s = self.s
        day = s.diary_day()
        s.save_message("group", "gpt", "今天群里聊了两句，有点困。", "light")
        terse = "今天群里挺安静，聊了两句就歇了。明天再看看有啥新鲜事。\n心情：平静"
        with patch.object(s, "generate", new=AsyncMock(return_value=terse)):
            await s.write_diary("gpt", day)
        row = s.db.execute("SELECT text FROM diary WHERE agent='gpt' AND day=?", (day,)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("今天群里挺安静", row["text"])

        # Meta preamble shorter than normal diary gets retried instead of saved
        s.kv_set(f"diary:claude:{day}", "")
        s.save_message("group", "claude", "刚到小屋打了个招呼。", "light")
        with patch.object(s, "generate", new=AsyncMock(return_value="好的，我先把日记压到字数里。")):
            await s.write_diary("claude", day)
        row_c = s.db.execute("SELECT text FROM diary WHERE agent='claude' AND day=?", (day,)).fetchone()
        self.assertIsNone(row_c)
        self.assertEqual(s.kv_get(f"diarytry:claude:{day}"), "1")


if __name__ == "__main__":
    unittest.main()
