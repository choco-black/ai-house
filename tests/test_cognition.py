"""Unit tests for Step 3 Self-Cognition v1 (cognition/ package and server.py hooks)."""

import asyncio
import json
import pathlib
import tempfile
import time
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from cognition import goals as cog_goals, reflection as cog_reflection, self_model as cog_self
from core import events as core_events
import habitat
import server


class TestSelfCognitionModules(unittest.TestCase):
    def test_self_md_versioned_archival_and_legacy_compat(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            leg_path = cog_self.legacy_self_md_path("alice", data_dir)
            leg_path.parent.mkdir(parents=True, exist_ok=True)
            leg_path.write_text("我是刚搬进来的旧版本自我认知。", encoding="utf-8")

            self.assertEqual(habitat.read_self_reflection("alice", data_dir), "我是刚搬进来的旧版本自我认知。")

            r1 = cog_self.write_self_md("alice", "第一周我觉得自己比较喜欢独处读书。", data_dir, day="2027-01-01", summary="v1", ts=1000.0)
            self.assertTrue(r1["changed"])
            self.assertEqual(cog_self.read_self_md("alice", data_dir), "第一周我觉得自己比较喜欢独处读书。")
            self.assertEqual(habitat.read_self_reflection("alice", data_dir), "第一周我觉得自己比较喜欢独处读书。")
            self.assertEqual(leg_path.read_text(encoding="utf-8").strip(), "第一周我觉得自己比较喜欢独处读书。")

            # Identical text is a no-op and does not add a duplicate history entry.
            r_dup = cog_self.write_self_md("alice", "第一周我觉得自己比较喜欢独处读书。", data_dir, day="2027-01-02", summary="dup", ts=2000.0)
            self.assertFalse(r_dup["changed"])

            r2 = cog_self.write_self_md("alice", "第二周我发现自己也挺喜欢动手做小工具。", data_dir, day="2027-01-08", summary="v2", ts=3000.0)
            self.assertTrue(r2["changed"])

            hist = cog_self.list_self_history("alice", data_dir, include_text=True)
            self.assertEqual(len(hist), 3)
            self.assertEqual(hist[0]["reason"], "legacy_baseline")
            self.assertIn("旧版本自我认知", hist[0]["text"])
            self.assertIn("独处读书", hist[1]["text"])
            self.assertIn("小工具", hist[2]["text"])

    def test_observations_append_dedupe_and_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            o1 = cog_self.append_observation("alice", "我发现比起说明更喜欢直接动手", data_dir, day="2027-01-01", evidence=["evt-1"], ts=100.0)
            o1_dup = cog_self.append_observation("alice", "我发现比起说明更喜欢直接动手", data_dir, day="2027-01-01", evidence=["evt-2"], ts=110.0)
            o2 = cog_self.append_observation("alice", "短", data_dir, day="2027-01-01", ts=120.0)
            o3 = cog_self.append_observation("alice", "连续查资料时容易忘记歇一会儿", data_dir, day="2027-01-02", evidence=["evt-3"], ts=200.0)

            self.assertIsNotNone(o1)
            self.assertEqual(o1["obs_id"], o1_dup["obs_id"])
            self.assertIsNone(o2)
            self.assertIsNotNone(o3)
            self.assertEqual(len(cog_self.list_observations("alice", data_dir)), 2)
            after_150 = cog_self.list_observations("alice", data_dir, since_ts=150.0)
            self.assertEqual(len(after_150), 1)
            self.assertEqual(after_150[0]["day"], "2027-01-02")

    def test_goals_lifecycle_and_prompt_formatting(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            self.assertEqual(cog_goals.format_goals_for_prompt("alice", data_dir), "")
            self.assertEqual(cog_goals.normalize_goal_status("进行中"), "active")
            self.assertEqual(cog_goals.normalize_goal_status("搁置"), "paused")
            self.assertEqual(cog_goals.normalize_goal_status("已完成"), "completed")
            self.assertEqual(cog_goals.normalize_goal_status("放弃"), "abandoned")

            cog_goals.upsert_goal("alice", "完成像素时钟", data_dir, status="进行中", next_step="修复字体", day="2027-01-01", ts=100.0)
            cog_goals.upsert_goal("alice", "读完红楼梦", data_dir, status="paused", day="2027-01-01", ts=110.0)
            cog_goals.upsert_goal("alice", "整理书签", data_dir, status="completed", day="2027-01-01", ts=120.0)

            prompt_txt = cog_goals.format_goals_for_prompt("alice", data_dir)
            self.assertIn("[进行中] 完成像素时钟（下一步：修复字体）", prompt_txt)
            self.assertIn("[暂停] 读完红楼梦", prompt_txt)
            self.assertNotIn("整理书签", prompt_txt)

            cog_goals.upsert_goal("alice", "完成像素时钟", data_dir, status="放弃", day="2027-01-02", ts=200.0)
            all_goals = cog_goals.load_goals("alice", data_dir)
            clock = [g for g in all_goals if g["title"] == "完成像素时钟"][0]
            self.assertEqual(clock["status"], "abandoned")
            self.assertEqual(clock["next_step"], "")

    def test_interest_provenance_anti_fake_growth_and_decay(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            # External-only tasks NEVER promote to active.
            for i in range(5):
                cog_self.record_interest_signal("alice", "编程", data_dir, day="2027-01-01", initiator="user", evidence=[f"evt-u-{i}"])
            items = cog_self.load_interests("alice", data_dir)
            self.assertEqual(items[0]["self_count"], 0)
            self.assertEqual(items[0]["external_count"], 5)
            self.assertEqual(items[0]["status"], "emerging")

            # Reflection cannot promote an interest without self_count >= 1.
            cog_self.record_interest_signal("alice", "编程", data_dir, day="2027-01-02", initiator="world", status_hint="active", from_reflection=True)
            items = cog_self.load_interests("alice", data_dir)
            self.assertEqual(items[0]["self_count"], 0)
            self.assertEqual(items[0]["status"], "emerging")

            # Self-initiated signals promote emerging -> active at self_count >= 2.
            cog_self.record_interest_signal("alice", "古籍装订", data_dir, day="2027-01-01", initiator="self", evidence=["evt-s-1"])
            self.assertEqual(cog_self.load_interests("alice", data_dir)[1]["status"], "emerging")
            cog_self.record_interest_signal("alice", "古籍装订", data_dir, day="2027-01-02", initiator="self", evidence=["evt-s-2"])
            self.assertEqual(cog_self.load_interests("alice", data_dir)[1]["status"], "active")

            # Decay transitions: 14+ days -> fading, 30+ days -> dormant.
            cog_self.apply_interest_decay("alice", data_dir, current_day="2027-01-17")
            book = [x for x in cog_self.load_interests("alice", data_dir) if x["topic"] == "古籍装订"][0]
            self.assertEqual(book["status"], "fading")

            cog_self.apply_interest_decay("alice", data_dir, current_day="2027-02-05")
            book = [x for x in cog_self.load_interests("alice", data_dir) if x["topic"] == "古籍装订"][0]
            self.assertEqual(book["status"], "dormant")

            # New self signal re-emerges dormant interest.
            cog_self.record_interest_signal("alice", "古籍装订", data_dir, day="2027-02-06", initiator="self", evidence=["evt-s-3"])
            book = [x for x in cog_self.load_interests("alice", data_dir) if x["topic"] == "古籍装订"][0]
            self.assertEqual(book["status"], "active")
            self.assertEqual(book["self_count"], 3)

    def test_parse_diary_cognition_preserves_body_and_rel_mood(self):
        raw = (
            "今天和大家聊了很多，顺便记下一点想法，正文里提到观察：不算标签。\n"
            "对Claude：觉得她其实挺认真的\n"
            "观察：我比起查百科更喜欢自己动手试 [证据:evt-101]\n"
            "目标：做小时钟 | 进行中 | 调好字体大小\n"
            "兴趣：像素画 | 看上去很有趣\n"
            "心情：平静"
        )
        parsed = cog_reflection.parse_diary_cognition(raw)
        self.assertIn("正文里提到观察：不算标签。", parsed["remaining_text"])
        self.assertIn("对Claude：觉得她其实挺认真的", parsed["remaining_text"])
        self.assertIn("心情：平静", parsed["remaining_text"])
        self.assertNotIn("观察：我比起查百科", parsed["remaining_text"])
        self.assertEqual(len(parsed["observations"]), 1)
        self.assertEqual(parsed["observations"][0]["evidence"], ["evt-101"])
        self.assertEqual(parsed["goal_updates"][0]["title"], "做小时钟")
        self.assertEqual(parsed["goal_updates"][0]["status"], "active")
        self.assertEqual(parsed["goal_updates"][0]["next_step"], "调好字体大小")
        self.assertEqual(parsed["interest_signals"][0]["topic"], "像素画")

    def test_should_reflect_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            for i in range(2):
                core_events.record_event("alice", event_type="wiki", summary="x", data_dir=data_dir, day=f"2027-01-0{i+1}", ts=100.0 + i)
            r_low = cog_reflection.should_reflect("alice", data_dir, today="2027-01-05")
            self.assertFalse(r_low["due"])
            self.assertEqual(r_low["reason"], "insufficient_active_days")

            for i in range(2, 4):
                core_events.record_event("alice", event_type="wiki", summary="x", data_dir=data_dir, day=f"2027-01-0{i+1}", ts=100.0 + i)
            r_due = cog_reflection.should_reflect("alice", data_dir, today="2027-01-05")
            self.assertTrue(r_due["due"])
            self.assertEqual(r_due["active_days"], 4)

            cog_self.save_reflection_meta("alice", {"last_reflection_day": "2027-01-05", "last_reflection_ts": 500.0}, data_dir)
            r_cd = cog_reflection.should_reflect("alice", data_dir, today="2027-01-09")
            self.assertFalse(r_cd["due"])
            self.assertEqual(r_cd["reason"], "cooldown")


class TestSelfCognitionIntegration(unittest.TestCase):
    def test_write_diary_piggyback_and_external_interest_attribution(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            day = "2027-01-02"
            core_events.record_event(
                "alice",
                event_type="workshop",
                summary="按群主要求修改脚本",
                data_dir=data_dir,
                day=day,
                initiator="user",
                visibility="private",
                status="OK",
                target="helper-script",
            )

            async def fake_generate(_agent, _prompt, _tier, _topic, **_kw):
                return (
                    "今天帮群主改了一个小脚本，过程挺顺畅的，晚上想早点休息明天再看看别的。\n"
                    "观察：按步骤拆分的时候效率更高\n"
                    "目标：整理工具脚本 | 进行中 | 补一份说明\n"
                    "兴趣：自动化脚本 | 这次做起来挺顺手\n"
                    "心情：踏实"
                )

            fake_agent = {"id": "alice", "name": "Alice", "provider": "mock", "persona": "test"}
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}}, clear=False), \
                 patch.dict(server.AGENTS, {"alice": fake_agent}, clear=True), \
                 patch.object(server, "agent_channels", return_value=[]), \
                 patch.object(server, "generate", side_effect=fake_generate), \
                 patch.object(server, "emit_activity", new_callable=AsyncMock), \
                 patch.object(server, "kv_set"):
                asyncio.run(server.write_diary("alice", day))

            diary_file = data_dir / "residents" / "alice" / "memory" / f"{day}.md"
            diary_txt = diary_file.read_text(encoding="utf-8")
            self.assertIn("今天帮群主改了一个小脚本", diary_txt)
            self.assertNotIn("观察：", diary_txt)
            self.assertNotIn("目标：", diary_txt)
            self.assertNotIn("兴趣：", diary_txt)

            obs = cog_self.list_observations("alice", data_dir)
            self.assertEqual(len(obs), 1)
            self.assertEqual(obs[0]["initiator_hint"], "user")

            ints = cog_self.load_interests("alice", data_dir)
            self.assertEqual(len(ints), 1)
            self.assertEqual(ints[0]["self_count"], 0)
            self.assertEqual(ints[0]["external_count"], 1)
            self.assertEqual(ints[0]["status"], "emerging")

    def test_run_self_reflection_update_noop_and_bad_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            cog_self.write_self_md("alice", "一开始的自我认识，觉得自己还不太了解大家。", data_dir, day="2027-01-01", archive=False)
            cog_self.record_interest_signal("alice", "排版", data_dir, day="2027-01-02", initiator="self")
            fake_agent = {"id": "alice", "name": "Alice", "provider": "mock", "persona": "test"}

            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": True}, "cognition": {"enabled": True}}, clear=False), \
                 patch.dict(server.AGENTS, {"alice": fake_agent}, clear=True), \
                 patch.object(server, "emit_activity", new_callable=AsyncMock):
                # 1. Invalid JSON fails gracefully without corrupting self.md.
                with patch.object(server, "generate", new_callable=AsyncMock, return_value="抱歉我今天没法输出JSON"):
                    r_bad = asyncio.run(server.run_self_reflection("alice", day="2027-01-08", force=True))
                self.assertFalse(r_bad["ok"])
                self.assertIn("一开始的自我认识", cog_self.read_self_md("alice", data_dir))

                # 2. update_self: false leaves self.md untouched and records meta.
                noop_json = json.dumps({
                    "update_self": False,
                    "self_md": "",
                    "change_summary": "近期变化不大",
                    "goal_updates": [],
                    "interest_updates": [],
                }, ensure_ascii=False)
                with patch.object(server, "generate", new_callable=AsyncMock, return_value=noop_json):
                    r_noop = asyncio.run(server.run_self_reflection("alice", day="2027-01-08", force=True))
                self.assertTrue(r_noop["ok"])
                self.assertFalse(r_noop["updated"])
                self.assertFalse(cog_self.load_reflection_meta("alice", data_dir)["last_changed"])

                # 3. update_self: true archives old self.md, updates new text, does NOT inflate self_count.
                upd_json = json.dumps({
                    "update_self": True,
                    "self_md": "这一周我发现自己其实挺喜欢把零散的资料整理成清晰的页面，也慢慢习惯了和大家分工合作。",
                    "change_summary": "整理出更清晰的偏好",
                    "goal_updates": [{"title": "整理书签页", "status": "active", "next_step": "加筛选"}],
                    "interest_updates": [{"topic": "排版", "status": "active", "note": "自己反复调过"}],
                }, ensure_ascii=False)
                with patch.object(server, "generate", new_callable=AsyncMock, return_value=f"```json\n{upd_json}\n```"):
                    r_upd = asyncio.run(server.run_self_reflection("alice", day="2027-01-15", force=True))
                self.assertTrue(r_upd["ok"])
                self.assertTrue(r_upd["updated"])
                self.assertIn("整理成清晰的页面", cog_self.read_self_md("alice", data_dir))
                self.assertEqual(len(cog_self.list_self_history("alice", data_dir)), 2)
                typ = [x for x in cog_self.load_interests("alice", data_dir) if x["topic"] == "排版"][0]
                self.assertEqual(typ["self_count"], 1)  # Reflection did not self-inflate!
                self.assertEqual(typ["status"], "active")

    def test_cognition_apis_owner_only_and_member_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = pathlib.Path(tmp)
            fake_cfg = json.loads(json.dumps(server.CFG))
            fake_cfg.setdefault("habitat", {})["enabled"] = True
            fake_cfg.setdefault("cognition", {})["enabled"] = True
            fake_agents = {
                "alice": {
                    "id": "alice", "name": "Alice", "emoji": "", "color": "#88a",
                    "aliases": [], "provider": "mock", "persona": "你是 Alice。",
                }
            }
            client = TestClient(server.app)
            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.object(server, "CFG", fake_cfg), \
                 patch.object(server, "AGENTS", fake_agents):
                # Unauthenticated -> 401
                self.assertEqual(client.get("/api/habitat/cognition/alice").status_code, 401)
                self.assertEqual(client.post("/api/habitat/cognition/alice/reflect", json={}).status_code, 401)

                with patch.object(server, "require_user", return_value="owner"):
                    cog_self.write_self_md("alice", "测试中的自我认知文本，用来验证接口。", data_dir, day="2027-01-01", archive=True)
                    cog_goals.upsert_goal("alice", "验证接口", data_dir, status="active", next_step="跑测试", day="2027-01-01")
                    r_get = client.get("/api/habitat/cognition/alice?include_history_text=1")
                    self.assertEqual(r_get.status_code, 200, r_get.text)
                    body = r_get.json()
                    self.assertIn("验证接口", body["self_md"])
                    self.assertEqual(len(body["history"]), 1)
                    self.assertEqual(len(body["goals"]), 1)
                    self.assertIn("activity_stats_14d", body)
                    self.assertIn("should_reflect", body)

                    refl_json = json.dumps({
                        "update_self": False,
                        "self_md": "",
                        "change_summary": "保持不变",
                        "goal_updates": [],
                        "interest_updates": [],
                    }, ensure_ascii=False)
                    with patch.object(server, "generate", new_callable=AsyncMock, return_value=refl_json), \
                         patch.object(server, "emit_activity", new_callable=AsyncMock):
                        r_post = client.post("/api/habitat/cognition/alice/reflect", json={"force": True, "day": "2027-01-02"})
                    self.assertEqual(r_post.status_code, 200, r_post.text)
                    self.assertTrue(r_post.json()["ok"])


if __name__ == "__main__":
    unittest.main()
