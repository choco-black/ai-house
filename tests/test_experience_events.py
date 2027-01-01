"""Unit tests for the unified personal experience event layer (core.events) and world.brief_for()."""

import asyncio
import json
import pathlib
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from core import events as core_events
import server
import world


class TestExperienceEvents(unittest.TestCase):
    def test_record_and_filter_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            core_events.record_event(
                "alice",
                event_type="wiki",
                summary="查了量子纠缠",
                data_dir=data_dir,
                day="2027-01-01",
                initiator="self",
                visibility="private",
                status="OK",
                target="量子纠缠",
                ts=1000.0,
            )
            core_events.record_event(
                "alice",
                event_type="discovery:book",
                summary="搜了红楼梦",
                data_dir=data_dir,
                day="2027-01-01",
                initiator="user",
                visibility="house_public",
                status="OK",
                target="红楼梦",
                ts=1010.0,
            )
            core_events.record_event(
                "alice",
                event_type="workshop",
                summary="构建中断",
                data_dir=data_dir,
                day="2027-01-02",
                initiator="self",
                visibility="private",
                status="PARTIAL",
                verified=False,
                target="pixel-clock",
                artifacts=["index.html"],
                ts=1020.0,
            )

            self.assertEqual(len(core_events.list_events("alice", data_dir, day="2027-01-01")), 2)
            self.assertEqual(len(core_events.list_events("alice", data_dir, event_type="discovery")), 1)
            self.assertEqual(len(core_events.list_events("alice", data_dir, initiator="self")), 2)
            self.assertEqual(len(core_events.list_events("alice", data_dir, visibility="house_public")), 1)
            newest = core_events.list_events("alice", data_dir, newest_first=True)[0]
            self.assertEqual(newest["target"], "pixel-clock")
            self.assertFalse(newest["verified"])

    def test_visibility_matrix(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            core_events.record_event(
                "alice",
                event_type="workshop",
                summary="私人草稿",
                data_dir=data_dir,
                day="2027-01-01",
                visibility="private",
                target="secret-tool",
                ts=100.0,
            )
            core_events.record_event(
                "alice",
                event_type="wiki",
                summary="和 Bob 查的资料",
                data_dir=data_dir,
                day="2027-01-01",
                visibility="shared",
                participants=["alice", "bob"],
                target="shared-topic",
                ts=200.0,
            )
            core_events.record_event(
                "alice",
                event_type="showcase",
                summary="公开发布",
                data_dir=data_dir,
                day="2027-01-01",
                visibility="house_public",
                target="public-game",
                ts=300.0,
            )

            alice_vis = [e["target"] for e in core_events.list_visible_events_for("alice", data_dir, resident_ids=["alice", "bob", "carol"])]
            bob_vis = [e["target"] for e in core_events.list_visible_events_for("bob", data_dir, resident_ids=["alice", "bob", "carol"])]
            carol_vis = [e["target"] for e in core_events.list_visible_events_for("carol", data_dir, resident_ids=["alice", "bob", "carol"])]

            self.assertEqual(alice_vis, ["secret-tool", "shared-topic", "public-game"])
            self.assertEqual(bob_vis, ["shared-topic", "public-game"])
            self.assertEqual(carol_vis, ["public-game"])

    def test_brief_for_isolates_private_events_and_shares_participants(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            core_events.record_event(
                "alice",
                event_type="workshop",
                summary="秘密小工具",
                data_dir=data_dir,
                day="2027-01-01",
                visibility="private",
                status="PARTIAL",
                verified=False,
                target="alice-secret-app",
                ts=100.0,
            )
            core_events.record_event(
                "alice",
                event_type="wiki",
                summary="和 Bob 一起看",
                data_dir=data_dir,
                day="2027-01-01",
                visibility="shared",
                participants=["alice", "bob"],
                target="shared-wiki-item",
                ts=200.0,
            )

            fake_agents = {"alice": {"name": "Alice"}, "bob": {"name": "Bob"}, "carol": {"name": "Carol"}}
            with patch.object(world, "S", server), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}, "world": {"life_sim": False}}, clear=False), \
                 patch.dict(server.AGENTS, fake_agents, clear=True), \
                 patch.object(server, "DATA_DIR", data_dir), \
                 patch.object(server, "diary_day", return_value="2027-01-01"), \
                 patch.object(world, "enabled", return_value=True), \
                 patch.object(world, "recent_log", return_value=[]), \
                 patch.object(world, "weather_text", return_value=""), \
                 patch.object(world, "library_text", return_value=""), \
                 patch.object(world, "news_updates", return_value=None), \
                 patch.object(world, "paper_text", return_value=""), \
                 patch.object(world, "notes", return_value=[]):
                alice_b = world.brief_for("alice")
                bob_b = world.brief_for("bob")
                carol_b = world.brief_for("carol")
                public_b = world.brief()

            self.assertIn("alice-secret-app", alice_b)
            self.assertIn("shared-wiki-item", alice_b)
            self.assertNotIn("alice-secret-app", bob_b)
            self.assertIn("shared-wiki-item", bob_b)
            self.assertNotIn("alice-secret-app", carol_b)
            self.assertNotIn("shared-wiki-item", carol_b)
            self.assertNotIn("alice-secret-app", public_b)

    def test_infer_initiator_classifications(self):
        self.assertEqual(core_events.infer_initiator("impulse", actor="alice"), "self")
        self.assertEqual(core_events.infer_initiator("admin", actor="alice"), "admin")
        self.assertEqual(core_events.infer_initiator("world", actor="alice"), "world")
        self.assertEqual(core_events.infer_initiator("chat", channel_kind="dm", last_sender="user", actor="alice"), "user")
        self.assertEqual(core_events.infer_initiator("chat", channel_kind="group", last_sender="bob", actor="alice"), "peer")
        self.assertEqual(core_events.infer_initiator("chat", channel_kind="group", last_sender="alice", actor="alice"), "self")

    def test_summarize_activity_stats(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            now = time.time()
            core_events.record_event("alice", event_type="wiki", summary="a", data_dir=data_dir, initiator="self", status="OK", verified=True, ts=now - 60)
            core_events.record_event("alice", event_type="reading", summary="b", data_dir=data_dir, initiator="self", status="OK", verified=True, ts=now - 50)
            core_events.record_event("alice", event_type="workshop", summary="c", data_dir=data_dir, initiator="user", status="PARTIAL", verified=False, ts=now - 40)
            core_events.record_event("alice", event_type="wiki", summary="old", data_dir=data_dir, initiator="self", status="OK", verified=True, ts=now - 40 * 86400)

            stats = core_events.summarize_activity_stats("alice", data_dir, days=30, now_ts=now)
            self.assertEqual(stats["total"], 3)
            self.assertEqual(stats["self_initiated"], 2)
            self.assertEqual(stats["external_initiated"], 1)
            self.assertEqual(stats["verified_ok"], 2)
            self.assertEqual(stats["failed_or_partial"], 1)
            self.assertEqual(stats["by_type"]["wiki"], 1)

    def test_write_diary_uses_events_jsonl_on_silent_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            day = "2027-01-01"
            core_events.record_event(
                "alice",
                event_type="workshop",
                summary="做了一半卡在字体",
                data_dir=data_dir,
                day=day,
                initiator="self",
                visibility="private",
                status="PARTIAL",
                verified=False,
                target="pixel-clock",
                artifacts=["index.html"],
            )
            captured_prompts = []

            async def fake_generate(_agent, prompt, _tier, _topic, **_kw):
                captured_prompts.append(prompt)
                return "今天自己鼓捣了像素时钟，虽然卡在字体显示，不过结构已经搭出来了，明天再继续。\n心情：专注"

            fake_agent = {"id": "alice", "name": "Alice", "provider": "mock", "persona": "test"}
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}}, clear=False), \
                 patch.dict(server.AGENTS, {"alice": fake_agent}, clear=True), \
                 patch.object(server, "agent_channels", return_value=[]), \
                 patch.object(server, "generate", side_effect=fake_generate), \
                 patch.object(server, "emit_activity", new_callable=AsyncMock), \
                 patch.object(server, "kv_set") as kv_mock:
                asyncio.run(server.write_diary("alice", day))

            self.assertTrue(captured_prompts, "Diary prompt should run even with zero chat messages")
            self.assertIn("[自主]", captured_prompts[0])
            self.assertIn("部分完成", captured_prompts[0])
            self.assertIn("pixel-clock", captured_prompts[0])
            kv_mock.assert_any_call(f"diary:alice:{day}", "done")

    def test_lookup_wiki_emits_structured_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            fake_wiki = {"ok": True, "title": "熵增定律", "extract": "孤立系统的熵不会减少。"}
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}, "wiki": {"enabled": True, "daily_limit": 10}}, clear=False), \
                 patch.object(server, "diary_day", return_value="2027-01-01"), \
                 patch("habitat.fetch_wiki_summary", new_callable=AsyncMock, return_value=fake_wiki):
                res = asyncio.run(server.lookup_wiki_for_resident("alice", "熵增定律", trigger="impulse"))

            self.assertTrue(res["ok"])
            evts = core_events.list_events("alice", data_dir, day="2027-01-01")
            self.assertEqual(len(evts), 1)
            self.assertEqual(evts[0]["type"], "wiki")
            self.assertEqual(evts[0]["initiator"], "self")
            self.assertEqual(evts[0]["visibility"], "private")
            self.assertEqual(evts[0]["target"], "熵增定律")


if __name__ == "__main__":
    unittest.main()
