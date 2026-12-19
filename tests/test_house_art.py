"""Seedream's drawings and automatic group photos (spec 011, 2026-12-16). Offline: the painter is mocked."""
import asyncio
import time
import unittest
from unittest.mock import AsyncMock, patch

from test_house_life import PAINTERS_ON, load

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64
DINNER = ("晚饭：Claude、Qwen做的鸡蛋炒粉丝（好吃）、蒜香炒青菜（家常）出锅了，GPT、DeepSeek、Gemini、Grok、GLM、Kimi、Seedream一起吃。")
EVERYONE = ["claude", "qwen", "gpt", "deepseek", "gemini", "grok", "glm", "kimi", "seedream"]


class HouseArt(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load(PAINTERS_ON)
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.s.UPLOAD_DIR = self.s.ROOT / "data" / "uploads"
        self.paint = AsyncMock(side_effect=lambda aid, prompt, refs: (JPEG + str(time.monotonic()).encode(), "m", 0.03))
        for p in (patch.object(self.s, "push_house", new=AsyncMock()), patch.object(self.s, "broadcast", new=AsyncMock()),
                  patch.object(self.s, "run_round", new=AsyncMock()), patch.object(self.s, "paint", new=self.paint),
                  patch.object(self.s, "asleep", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        self.s.photo_hints.clear()
        self.s.art_hints.clear()
        self.s._group_state["day"] = ""
        for a in self.s.AGENTS:
            self.s.house[a] = {"room": "dining", "status": "chatting"}

    def test_parse_chained_tags(self):
        _, acts = self.s.parse_actions("[拍照 Claude抱着掌机] [去 客厅] [吃 半锅 白粥]")
        self.assertEqual([a[0] for a in acts], ["拍照", "去", "吃"])
        self.assertEqual(acts[0][2], "")
        _, acts = self.s.parse_actions("[画画 水彩：火锅小卡片]")
        self.assertEqual(acts, [("画画", "水彩：火锅小卡片", "")])

    async def test_drawing_cap_is_separate_from_photos(self):
        s = self.s
        t = time.time()
        for i in range(5):
            with patch.object(time, "time", return_value=t + i * 3600):
                self.assertIsNotNone(await s.take_photo(["seedream", "gpt"][i % 2], "group", f"第{i}张"))
        self.assertTrue(s.photo_refusal("seedream"))  # 5 photos: the house is done taking photos today
        for i in range(3):
            with patch.object(time, "time", return_value=t + 6 * 3600 + i * 3700):
                pid = await s.draw_art("seedream", "group", f"水彩：Kimi和GLM第{i}张 [去 阁楼]")
                self.assertIsNotNone(pid)
        row = s.db.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
        self.assertEqual((row["kind"], row["photographer"]), ("art", "seedream"))
        self.assertNotIn("[", row["caption"])
        self.assertEqual(set(row["subjects"].split(",")), {"kimi", "glm"})
        self.assertIn("水彩", self.paint.call_args.args[1])
        msg = s.db.execute("SELECT text FROM messages WHERE id=?", (row["message"],)).fetchone()["text"]
        self.assertIn("🎨", msg)
        with patch.object(time, "time", return_value=t + 12 * 3600):
            self.assertIsNone(await s.draw_art("seedream", "group", "第4张"))  # 3 a day
        self.assertIsNone(await s.draw_art("gpt", "group", "GPT 不画画"))
        self.assertAlmostEqual(s.art_month_spend("seedream"), 0.09)

    def test_art_prompt_and_hints(self):
        s = self.s
        self.assertEqual(s.art_prompt("gpt"), "")
        self.assertIn("今天已经画了 0 张", s.art_prompt("seedream"))
        s.note_art_intent("seedream", "我回阁楼接着画火锅小卡片", [])
        s.note_art_intent("grok", "豆包给我画一张举铁的", [])
        s.note_art_intent("grok", "今晚吃什么", [])
        self.assertEqual(len(s.art_hints), 2)
        self.assertIn("火锅小卡片", s.art_prompt("seedream"))
        s.on_world_log("act", ["seedream"], "Seedream：在阁楼给火锅速写上色。")
        self.assertIn("上色", s.art_hints[-1]["text"])

    async def test_group_photo_at_a_full_dinner(self):
        s = self.s
        with patch.object(s, "photo_ref", return_value=b"ref"):
            s.on_world_log("meal", EVERYONE, DINNER)
            self.assertEqual(s._group_state["day"], s.photo_day())
            s.on_world_log("meal", EVERYONE, DINNER)  # one a day: no second task
            pid = await s.take_group_photo(s.group_painter(EVERYONE), EVERYONE, "meal", DINNER)
        row = s.db.execute("SELECT * FROM photos WHERE id=?", (pid,)).fetchone()
        self.assertEqual(row["kind"], "group")
        self.assertIn(row["photographer"], ("seedream", "gpt"))
        self.assertEqual(len(row["subjects"].split(",")), 9)
        self.assertTrue(row["caption"].startswith("晚饭合照 · 鸡蛋炒粉丝、蒜香炒青菜"))
        prompt, refs = self.paint.call_args.args[1], self.paint.call_args.args[2]
        self.assertIn("一共 9 个人", prompt)
        self.assertEqual(len(refs), 9)
        self.assertIsNone(await s.take_group_photo("seedream", EVERYONE, "meal", DINNER))  # daily cap 1
        self.assertEqual(s.photos_today(), 0)  # the group photo is not one of the house's 5 photos

    def test_small_or_absent_meals_get_no_group_photo(self):
        s = self.s
        s.on_world_log("meal", EVERYONE[:5], "DeepSeek、Grok、GLM、Kimi、Seedream没来吃早饭。")
        s.on_world_log("meal", EVERYONE[:4], "午饭：Claude做的面出锅了，Qwen、GPT、DeepSeek一起吃。")
        s.on_world_log("meal", ["claude", "qwen", "kimi", "glm", "grok"], "午饭：Claude做的面出锅了，大家一起吃。")  # no painter there
        self.assertEqual(s._group_state["day"], "")


if __name__ == "__main__":
    unittest.main()
