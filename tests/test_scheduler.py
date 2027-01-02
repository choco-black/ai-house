"""Unit tests for Step 4 personal scheduling (core.scheduler, world.maybe_impulse, server actions/APIs)."""

import asyncio
import json
import pathlib
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from core import events as core_events, scheduler as core_scheduler
import habitat
import server
import world


class TestSchedulerCore(unittest.TestCase):
    def test_parse_wakeup_spec_variants_and_clamping(self):
        ref = datetime(2027, 1, 2, 14, 0, 0, tzinfo=timezone.utc)
        now_ts = ref.timestamp()

        p_min = core_scheduler.parse_wakeup_spec("45分钟 继续读卷一", ref)
        self.assertIsNotNone(p_min)
        self.assertAlmostEqual(p_min[0] - now_ts, 45 * 60, delta=1.0)
        self.assertEqual(p_min[1], "继续读卷一")

        p_half = core_scheduler.parse_wakeup_spec("半小时后 回工坊调样式", ref)
        self.assertAlmostEqual(p_half[0] - now_ts, 30 * 60, delta=1.0)
        self.assertEqual(p_half[1], "回工坊调样式")

        p_hr = core_scheduler.parse_wakeup_spec("2小时后 看进度", ref)
        self.assertAlmostEqual(p_hr[0] - now_ts, 2 * 3600, delta=1.0)
        self.assertEqual(p_hr[1], "看进度")

        p_clk = core_scheduler.parse_wakeup_spec("16:30 核对目录", ref)
        self.assertEqual(datetime.fromtimestamp(p_clk[0], tz=timezone.utc).hour, 16)
        self.assertEqual(datetime.fromtimestamp(p_clk[0], tz=timezone.utc).minute, 30)
        self.assertEqual(p_clk[1], "核对目录")

        p_tmrw = core_scheduler.parse_wakeup_spec("明早8点 继续整理", ref)
        dt_tmrw = datetime.fromtimestamp(p_tmrw[0], tz=timezone.utc)
        self.assertEqual((dt_tmrw.day, dt_tmrw.hour, dt_tmrw.minute), (3, 8, 0))

        # Clamping: 2 minutes -> 15 minutes; 72 hours -> 24 hours.
        p_low = core_scheduler.parse_wakeup_spec("2分钟 太快了", ref)
        self.assertAlmostEqual(p_low[0] - now_ts, 15 * 60, delta=1.0)
        p_high = core_scheduler.parse_wakeup_spec("72小时 太久了", ref)
        self.assertAlmostEqual(p_high[0] - now_ts, 24 * 3600, delta=1.0)

        self.assertIsNone(core_scheduler.parse_wakeup_spec("随便什么时候", ref))

    def test_schedule_preserves_state_fields_and_consume_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            st = habitat.default_state("claude")
            st["resident_uid"] = "claude-keep-me"
            st["reading"] = {"book1": {"pct": 11, "ts": 100.0}}
            habitat.save_state("claude", st, data_dir)

            ref = datetime(2027, 1, 2, 14, 0, 0, tzinfo=timezone.utc)
            res = core_scheduler.schedule_wakeup("claude", "40分钟 对完卷一目录", data_dir, now=ref)
            self.assertTrue(res["ok"])

            after = habitat.load_state("claude", data_dir)
            self.assertEqual(after["resident_uid"], "claude-keep-me")
            self.assertEqual(after["reading"]["book1"]["pct"], 11)
            self.assertEqual(after["next_wakeup_reason"], "对完卷一目录")

            ctx = habitat.resident_prompt_context("claude", data_dir)
            self.assertIn("个人预约", ctx)
            self.assertIn("对完卷一目录", ctx)

            reason = core_scheduler.consume_wakeup("claude", data_dir, now_ts=ref.timestamp() + 2500)
            self.assertEqual(reason, "对完卷一目录")
            sc = core_scheduler.get_schedule("claude", data_dir)
            self.assertEqual(sc["next_wakeup"], 0.0)
            self.assertGreater(sc["last_personal_wakeup_at"], 0.0)

    def test_expire_stale_wakeups(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            now = 1_800_000_000.0
            habitat.save_state("old", {**habitat.default_state("old"), "next_wakeup": now - 15 * 3600, "next_wakeup_reason": "过期"}, data_dir)
            habitat.save_state("fresh", {**habitat.default_state("fresh"), "next_wakeup": now - 2 * 3600, "next_wakeup_reason": "刚到点"}, data_dir)

            expired = core_scheduler.expire_stale_wakeups(["old", "fresh"], data_dir, now_ts=now, max_overdue_hours=12.0)
            self.assertEqual(expired, ["old"])
            self.assertEqual(core_scheduler.get_schedule("old", data_dir)["next_wakeup"], 0.0)
            self.assertGreater(core_scheduler.get_schedule("fresh", data_dir)["next_wakeup"], 0.0)


class TestSchedulerIntegration(unittest.TestCase):
    def test_maybe_impulse_tier1_scheduled_wakeup_bypasses_chance(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = pathlib.Path(tmp)
                now = time.time()
                habitat.save_state("claude", {
                    **habitat.default_state("claude"),
                    "next_wakeup": now - 120,
                    "next_wakeup_reason": "把卷一目录对完",
                }, data_dir)
                world._impulse_at[0] = 0.0
                world._scheduled_impulse_at[0] = 0.0
                fake_agents = {"claude": {"id": "claude", "name": "Claude"}, "gpt": {"id": "gpt", "name": "GPT"}}
                kv_store = {}
                with patch.object(world, "S", server), \
                     patch.dict(server.CFG, {
                         "habitat": {"enabled": True},
                         "world": {"impulses": True, "impulse_gap_minutes": 8, "impulse_chance": 0.0},
                     }, clear=False), \
                     patch.dict(server.AGENTS, fake_agents, clear=True), \
                     patch.object(server, "DATA_DIR", data_dir), \
                     patch.object(server, "kv_get", side_effect=lambda k, d=None: kv_store.get(k, d)), \
                     patch.object(server, "kv_set", side_effect=lambda k, v: kv_store.__setitem__(k, v)), \
                     patch.object(world, "at_home", return_value=["claude", "gpt"]), \
                     patch.object(world, "can_talk_id", return_value=True), \
                     patch.object(world, "impulse_quota", return_value=5), \
                     patch.object(server, "impulse", new_callable=AsyncMock) as mock_imp:
                    await world.maybe_impulse()
                    await asyncio.sleep(0)
                    mock_imp.assert_called_once_with("claude", wakeup_reason="把卷一目录对完")
                self.assertEqual(core_scheduler.get_schedule("claude", data_dir)["next_wakeup"], 0.0)

        asyncio.run(_run())

    def test_maybe_impulse_tier2_anti_starvation_single_arg(self):
        async def _run():
            with tempfile.TemporaryDirectory() as tmp:
                data_dir = pathlib.Path(tmp)
                now = time.time()
                habitat.save_state("recent", {**habitat.default_state("recent"), "last_impulse_at": now - 600}, data_dir)
                habitat.save_state("starved", {**habitat.default_state("starved"), "last_impulse_at": now - 15 * 3600}, data_dir)
                world._impulse_at[0] = 0.0
                fake_agents = {"recent": {"id": "recent", "name": "Recent"}, "starved": {"id": "starved", "name": "Starved"}}
                kv_store = {}
                with patch.object(world, "S", server), \
                     patch.dict(server.CFG, {
                         "habitat": {"enabled": True},
                         "world": {"impulses": True, "impulse_gap_minutes": 0, "impulse_chance": 1.0},
                     }, clear=False), \
                     patch.dict(server.AGENTS, fake_agents, clear=True), \
                     patch.object(server, "DATA_DIR", data_dir), \
                     patch.object(server, "kv_get", side_effect=lambda k, d=None: kv_store.get(k, d)), \
                     patch.object(server, "kv_set", side_effect=lambda k, v: kv_store.__setitem__(k, v)), \
                     patch.object(world, "at_home", return_value=["recent", "starved"]), \
                     patch.object(world, "can_talk_id", return_value=True), \
                     patch.object(world, "impulse_quota", return_value=5), \
                     patch.object(server, "impulse", new_callable=AsyncMock) as mock_imp:
                    await world.maybe_impulse()
                    await asyncio.sleep(0)
                    mock_imp.assert_called_once_with("starved")

        asyncio.run(_run())

    def test_schedule_actions_are_private_and_inject_prompt(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            said, acts = server.parse_actions("[预约 45分钟 自己继续看书]")
            self.assertEqual(said, "")
            self.assertEqual(acts[0][0], "预约")

            fake_agent = {"id": "claude", "name": "Claude", "emoji": "", "color": "#d86", "aliases": [], "provider": "mock", "persona": "test"}
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}}, clear=False), \
                 patch.dict(server.AGENTS, {"claude": fake_agent}, clear=True), \
                 patch.object(server, "push_house", new_callable=AsyncMock), \
                 patch.object(world, "log") as mock_log:
                asyncio.run(server.apply_actions(fake_agent, "self:claude", acts, 1))
                mock_log.assert_not_called()
            self.assertEqual(core_events.list_events("claude", data_dir), [])
            self.assertEqual(core_scheduler.get_schedule("claude", data_dir)["next_wakeup_reason"], "自己继续看书")

            prompt = server.impulse_prompt(wakeup_reason="自己继续看书")
            self.assertIn("自己继续看书", prompt)

            _said2, acts2 = server.parse_actions("[取消预约]")
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}}, clear=False), \
                 patch.dict(server.AGENTS, {"claude": fake_agent}, clear=True), \
                 patch.object(server, "push_house", new_callable=AsyncMock):
                asyncio.run(server.apply_actions(fake_agent, "self:claude", acts2, 1))
            self.assertEqual(core_scheduler.get_schedule("claude", data_dir)["next_wakeup"], 0.0)

    def test_scheduler_owner_apis(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            fake_cfg = json.loads(json.dumps(server.CFG))
            fake_cfg.setdefault("habitat", {})["enabled"] = True
            fake_agents = {
                "claude": {
                    "id": "claude", "name": "Claude", "emoji": "", "color": "#d86",
                    "aliases": [], "provider": "mock", "persona": "你是 Claude。",
                }
            }
            client = TestClient(server.app)
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.object(server, "CFG", fake_cfg), \
                 patch.object(server, "AGENTS", fake_agents):
                self.assertEqual(client.get("/api/habitat/scheduler").status_code, 401)
                self.assertEqual(client.post("/api/habitat/scheduler/claude", json={"spec": "30分钟 读一节"}).status_code, 401)

                with patch.object(server, "require_user", return_value="owner"):
                    r_set = client.post("/api/habitat/scheduler/claude", json={"spec": "30分钟 读一节"})
                    self.assertEqual(r_set.status_code, 200, r_set.text)
                    self.assertTrue(r_set.json()["ok"])

                    r_get = client.get("/api/habitat/scheduler")
                    self.assertEqual(r_get.status_code, 200, r_get.text)
                    body = r_get.json()
                    self.assertEqual(body["residents"][0]["next_wakeup_reason"], "读一节")

                    r_clr = client.post("/api/habitat/scheduler/claude", json={"action": "clear"})
                    self.assertEqual(r_clr.status_code, 200, r_clr.text)
                    self.assertEqual(core_scheduler.get_schedule("claude", data_dir)["next_wakeup"], 0.0)


if __name__ == "__main__":
    unittest.main()
