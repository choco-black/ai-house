"""House photos and photo wall (spec 010, 2026-12-14). Offline: the painter is mocked."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from test_house_life import PAINTERS_ON, load

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


class HousePhotos(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load(PAINTERS_ON)
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.s.UPLOAD_DIR = self.s.ROOT / "data" / "uploads"
        self.paint = AsyncMock(side_effect=lambda aid, prompt, refs: (JPEG + str(time.monotonic()).encode(), "m", 0.05))
        for p in (patch.object(self.s, "push_house", new=AsyncMock()), patch.object(self.s, "broadcast", new=AsyncMock()),
                  patch.object(self.s, "run_round", new=AsyncMock()), patch.object(self.s, "paint", new=self.paint),
                  patch.object(self.s, "asleep", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.s.photo_hints.clear()
        for a in self.s.AGENTS:
            self.s.house[a] = {"room": "kitchen", "status": "chatting"}

    def test_action_and_painters(self):
        self.assertEqual(self.s.ACTION_RE.match("[拍照 Kimi偷吃布丁]").group(1), "拍照")
        self.assertEqual(set(self.s.PAINTERS), {"gemini", "seedream", "gpt"})

    async def test_photo_posts_and_hangs_on_wall(self):
        s = self.s
        pid = await s.take_photo("gemini", "group", "Kimi偷吃GLM的布丁被抓现行")
        self.assertIsNotNone(pid)
        row = s.db.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
        self.assertEqual(row["photographer"], "gemini")
        self.assertEqual(set(row["subjects"].split(",")), {"kimi", "glm"})
        msg = s.db.execute("SELECT * FROM messages WHERE id=?", (row["message"],)).fetchone()
        self.assertEqual((msg["channel"], msg["sender"]), ("group", "gemini"))
        self.assertIn(f"[图片:{row['sha']}]", msg["text"])
        self.assertTrue(s.image_path(row["sha"]).is_file())
        self.assertAlmostEqual(s.photo_month_spend("gemini"), 0.05)
        self.assertIsNone(await s.take_photo("gemini", "group", "又一张"))  # 30 min cooldown
        self.assertIsNone(await s.take_photo("kimi", "group", "Kimi 不会拍照"))

    async def test_daily_cap_and_budget(self):
        s = self.s
        t = time.time()
        for i in range(5):
            with patch.object(time, "time", return_value=t + i * 3600):
                self.assertIsNotNone(await s.take_photo(["gemini", "seedream", "gpt", "seedream", "gpt"][i], "group", f"第{i}张"))
        with patch.object(time, "time", return_value=t + 6 * 3600):
            self.assertIsNone(await s.take_photo("seedream", "group", "第6张"))
        self.assertTrue(s.photo_refusal("gemini"))  # house cap reached (Gemini is also at her one a day)
        s.db.execute("DELETE FROM photos")
        self.assertAlmostEqual(s.gemini_spend(), 0.05)  # one account, one 10 USD hard cap: photos count for chat too
        s.kv_set(f"photo_spend:{s.photo_day()[:7]}:gemini", "1.5")
        self.assertEqual(s.photo_refusal("gemini"), "这个月拍照的预算用完了")
        s.kv_set(f"photo_spend:{s.photo_day()[:7]}:gemini", "0")
        s.record_usage(s.AGENTS["gemini"], {"provider": "gemini_api", "_usage": {"tin": 1, "tout": 1, "cost": 6.0}}, "m", "", "")
        self.assertEqual(s.photo_refusal("gemini"), "这个月拍照的预算用完了")  # chat keeps its last 4 USD
        self.assertEqual(s.photo_refusal("seedream"), "")

    def test_gemini_only_hinted_when_alone(self):
        s = self.s
        s.on_world_log("dish", ["kimi"], "Kimi把糖当成盐放了。")
        self.assertNotIn("gemini", s.photo_hints[-1]["who"])
        self.assertEqual(len(s.photo_hints[-1]["who"]), 1)  # one photographer per moment, taking turns (2026-12-17)
        self.assertIn(s.photo_hints[-1]["who"][0], {"gpt", "seedream"})

    async def test_turns_go_to_whoever_shot_least(self):
        s = self.s
        await s.take_photo("seedream", "group", "Kimi偷吃GLM的布丁")
        s.on_world_log("dish", ["kimi"], "Kimi把糖当成盐放了。")
        self.assertEqual(s.photo_hints[-1]["who"], ["gpt"])
        self.assertIn("轮到你", s.photo_prompt("gpt"))

    def test_everyone_gets_reference_sheets(self):
        s = self.s
        s.house["claude"] = {"room": "attic", "status": "working"}  # not in the kitchen
        subj = s.photo_subjects("seedream", "大家围着灶台抢最后一块鸡翅")
        self.assertIn("seedream", subj)
        self.assertNotIn("claude", subj)
        self.assertEqual(len(subj), len(s.AGENTS) - 1)
        self.assertLessEqual(len(s.photo_subjects("gemini", "大家围着灶台")), 3)
        self.assertEqual(len(s.art_subjects("线稿：大家新年新衣服的全身小稿", "seedream")), len(s.AGENTS))
        self.assertEqual(s.art_subjects("水彩：小鹰星云", "seedream"), [])

    def test_world_moment_hints_present_photographers_only(self):
        s = self.s
        s.house["seedream"] = {"room": "attic", "status": "working"}
        s.house["gpt"] = {"room": "attic", "status": "working"}
        s.on_world_log("dish", ["kimi"], "Kimi做的红烧肉糊了。")
        s.on_world_log("dish", ["kimi"], "Kimi把桌上剩的面收进了冰箱。")  # not photo-worthy
        self.assertEqual(len(s.photo_hints), 1)
        self.assertEqual(s.photo_hints[0]["who"], ["gemini"])
        p1 = s.photo_prompt("gemini")
        self.assertIn("糊了", p1)
        s.photo_prompt("gemini")
        self.assertNotIn("糊了", s.photo_prompt("gemini"))  # shown twice at most
        self.assertNotIn("糊了", s.photo_prompt("seedream"))
        self.assertEqual(s.photo_prompt("kimi"), "")
        s.photo_hints[0]["ts"] -= 3 * 3600
        self.assertEqual(s.live_hints("gemini"), [])


if __name__ == "__main__":
    unittest.main()


class PhotosOffByDefault(unittest.TestCase):
    def test_no_painters_without_config(self):
        s, temp = load()
        self.addCleanup(temp.cleanup)
        self.addCleanup(s.db.close)
        self.assertEqual(s.PAINTERS, {})
        self.assertEqual(s.ARTISTS, [])
        self.assertEqual(s.photo_refusal("gpt"), "不会拍照")
