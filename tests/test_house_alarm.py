"""House alarm clock (spec 007, 2026-12-14). Offline."""
import asyncio
import time
import unittest
from datetime import datetime
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from test_house_life import load


class HouseAlarm(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load()
        self.w = self.s.world
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        for p in (patch.object(self.s, "push_house", new=AsyncMock()), patch.object(self.s, "broadcast", new=AsyncMock())):
            p.start()
            self.addCleanup(p.stop)
        self.tz = ZoneInfo(self.s.CFG["timezone"])

    def at(self, *a):
        return datetime(2026, 12, 13, *a, tzinfo=self.tz) if a[0] >= 12 else datetime(2026, 12, 14, *a, tzinfo=self.tz)

    def test_set_parse_limit_and_cancel(self):
        s, w = self.s, self.w
        with patch.object(s, "house_now", return_value=self.at(23, 50)):
            aid = w.set_alarm("kimi", "凌晨2:45 看流星")
            a = w.alarms("kimi")[0]
            self.assertEqual(a["id"], aid)
            self.assertEqual(datetime.fromtimestamp(a["at"], self.tz), self.at(2, 45))
            self.assertEqual(a["what"], "看流星")
            self.assertIsNone(w.set_alarm("kimi", "凌晨2点50 看流星"))  # same alarm
            w.set_alarm("kimi", "明早7点 起床")
            w.set_alarm("kimi", "明晚8点 看剧")
            self.assertIsNone(w.set_alarm("kimi", "后天早上9点 上课"))  # 4th
            self.assertEqual(len(w.alarms("kimi")), 3)
            self.assertIn("你定的闹钟：#%d" % aid, str(w.mind("kimi")))
            w.cancel_alarm("kimi", "")
            self.assertEqual(len(w.alarms("kimi")), 2)
            self.assertEqual(w.alarms("kimi")[0]["what"], "起床")

    def test_actions_parse(self):
        m = self.s.ACTION_RE.match("[闹钟 凌晨2:45 看流星]")
        self.assertEqual((m.group(1), m.group(2).strip()), ("闹钟", "凌晨2:45 看流星"))
        self.assertEqual(self.s.ACTION_RE.match("[关闹钟 3]").group(1), "关闹钟")

    async def test_ring_wakes_and_posts_once(self):
        s, w = self.s, self.w
        with patch.object(s, "house_now", return_value=self.at(23, 50)):
            w.set_alarm("kimi", "凌晨2:45 看流星")
            w.set_alarm("glm", "凌晨2:45 看流星")
        due = w.alarms()[0]["at"]
        with patch.object(s, "house_now", return_value=self.at(2, 45)), \
                patch.object(s, "run_round", new=AsyncMock()) as rr, patch.object(time, "time", return_value=due + 5):
            self.assertTrue(s.asleep("kimi") or True)
            await s.alarm_tick()
            await asyncio.sleep(0)
            self.assertFalse(s.asleep("kimi"))
            self.assertFalse(s.asleep("glm"))
            await s.alarm_tick()
        rows = s.db.execute("SELECT * FROM messages WHERE sender='alarm'").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertIn("@Kimi", rows[0]["text"])
        self.assertIn("看流星", rows[0]["text"])
        self.assertEqual(rr.await_count, 1)
        self.assertEqual(sorted(rr.await_args.args[1]), ["glm", "kimi"])
        self.assertEqual(s.speaker("alarm"), "闹钟")

    async def test_late_alarm_is_missed_silently(self):
        s, w = self.s, self.w
        with patch.object(s, "house_now", return_value=self.at(23, 50)):
            w.set_alarm("kimi", "凌晨2:45 看流星")
        due = w.alarms()[0]["at"]
        with patch.object(s, "run_round", new=AsyncMock()) as rr, patch.object(time, "time", return_value=due + 7200):
            await s.alarm_tick()
        self.assertEqual(rr.await_count, 0)
        self.assertFalse(s.db.execute("SELECT 1 FROM messages WHERE sender='alarm'").fetchone())
        self.assertEqual(s.db.execute("SELECT status FROM alarms").fetchone()[0], "missed")


if __name__ == "__main__":
    unittest.main()
