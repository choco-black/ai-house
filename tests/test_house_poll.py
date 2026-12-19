"""House polls (spec 009, 2026-12-14). Offline."""
import asyncio
import time
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from test_house_life import load


class HousePoll(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.rounds = AsyncMock()
        for p in (patch.object(self.s, "push_house", new=AsyncMock()), patch.object(self.s, "broadcast", new=AsyncMock()),
                  patch.object(self.s, "start_group_round", new=self.rounds)):
            p.start()
            self.addCleanup(p.stop)
        self.tz = ZoneInfo(self.s.CFG["timezone"])

    def test_actions_parse(self):
        rx = self.s.ACTION_RE
        m = rx.match("[发起投票 火锅汤底 | 清汤/牛油/番茄 | 今晚5点 | 多选2]")
        self.assertEqual(m.group(1), "发起投票")
        self.assertEqual(rx.match("[投票 3 牛油/番茄]").group(1), "投票")
        self.assertEqual(rx.match("[结束投票 3]").group(1), "结束投票")

    def test_resident_create_deadline_and_limits(self):
        s = self.s
        with patch.object(s, "house_now", return_value=datetime(2026, 12, 14, 15, 0, tzinfo=self.tz)):
            now = s.house_now().timestamp()
            with patch.object(time, "time", return_value=now):
                p = s.resident_poll("glm", "group", "火锅汤底投哪个 | 清汤/牛油/冬阴功/猪肚鸡/番茄/寿喜锅 | 今晚5点 | 多选2")
                self.assertIsNotNone(p)
                self.assertEqual(datetime.fromtimestamp(p["deadline"], self.tz).hour, 17)
                self.assertEqual(p["multi"], 2)
                self.assertEqual(len(p["options"]), 6)
                self.assertIsNone(s.resident_poll("glm", "group", "再来一个 | a/b"))  # her 2nd open poll
                d = s.resident_poll("kimi", "group", "看什么电影 | 甲/乙")
                self.assertAlmostEqual(d["deadline"], now + 2 * 3600, delta=2)  # default 2 h
                self.assertEqual(d["multi"], 1)
                self.assertIsNone(s.resident_poll("qwen", "group", "九个 | " + "/".join("abcdefghi")))
                s.resident_poll("qwen", "group", "第三个 | a/b")
                self.assertIsNone(s.resident_poll("gpt", "group", "第四个 | a/b"))  # house max 3
                self.assertIsNone(s.resident_poll("gemini", "dm:gemini", "私聊 | a/b"))

    async def test_vote_replace_early_close_once(self):
        s = self.s
        p, _ = s.create_poll("user", "group", "汤底", ["清汤", "牛油", "番茄"], time.time() + 3600, 2)
        q, rest = s.find_poll_for_vote("kimi", "group", "牛油/番茄")
        self.assertEqual(q["id"], p["id"])
        await s.vote_and_maybe_close(q, "kimi", s.pick_options(q, rest))
        await s.vote_and_maybe_close(s.poll_get(p["id"]), "kimi", s.pick_options(q, "清汤"))  # changes her mind
        self.assertEqual(s.poll_get(p["id"])["votes"]["kimi"], [0])
        q, rest = s.find_poll_for_vote("glm", "group", f"#{p['id']} 2")
        self.assertEqual(s.pick_options(q, rest), [1])
        self.assertIn("你还没投", s.poll_prompt("group", "qwen"))
        for v in s.poll_voters(p):
            await s.vote_and_maybe_close(s.poll_get(p["id"]), v, [1])
        done = s.poll_get(p["id"])
        self.assertEqual(done["status"], "closed")  # everyone voted
        self.assertEqual(self.rounds.await_count, 1)
        self.assertIsNone(await s.close_poll(done))  # closes only once
        notes = s.db.execute("SELECT text FROM messages WHERE sender='poll'").fetchall()
        self.assertEqual(len(notes), 1)
        self.assertIn("票最多的是：牛油", notes[0]["text"])
        self.assertEqual(s.poll_prompt("group", "kimi"), "")

    async def test_deadline_tie_and_very_late(self):
        s = self.s
        p, _ = s.create_poll("user", "group", "汤底", ["清汤", "牛油"], time.time() + 900, 1)
        s.cast_vote(p, "kimi", [0])
        s.cast_vote(s.poll_get(p["id"]), "glm", [1])
        await s.poll_tick(now=p["deadline"] + 1)
        text = s.db.execute("SELECT text FROM messages WHERE sender='poll'").fetchone()["text"]
        self.assertIn("平票：清汤、牛油", text)
        await s.poll_tick(now=p["deadline"] + 60)
        self.assertEqual(s.db.execute("SELECT COUNT(*) FROM messages WHERE sender='poll'").fetchone()[0], 1)
        self.assertEqual(self.rounds.await_count, 1)
        q, _ = s.create_poll("user", "group", "很晚", ["a", "b"], time.time() + 900, 1)
        s.cast_vote(q, "kimi", [0])
        with patch.object(time, "time", return_value=q["deadline"] + 7 * 3600):
            await s.poll_tick()
        self.assertEqual(self.rounds.await_count, 1)  # no round when 7 h late
        self.assertIn("小屋关着", s.db.execute("SELECT text FROM messages WHERE sender='poll' ORDER BY id DESC").fetchone()["text"])


if __name__ == "__main__":
    unittest.main()
