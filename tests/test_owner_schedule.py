"""The owner's scheduled posts (data/owner_schedule.json): due entries go out once through the same
path as /api/send, future ones wait, stale ones expire, and the fridge/order extras are applied."""
import asyncio
import importlib.util
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo  # noqa: F401  imported before load(): patch.dict(sys.modules) would drop it again

ROOT = Path(__file__).resolve().parents[1]


def load():
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(ROOT / f, home)
    shutil.copytree(ROOT / "personas", home / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["timezone"] = "America/Chicago"
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("house_owner_schedule_test", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", AIHOUSE_CONFIG="config.json"), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, temp


class OwnerSchedule(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.rounds = []
        for p in (patch.object(self.s, "broadcast", new=AsyncMock()),
                  patch.object(self.s, "plan_round", new=AsyncMock(return_value=(["gemini"], "light"))),
                  patch.object(self.s, "run_round", new=AsyncMock(side_effect=lambda *a, **k: self.rounds.append(a)))):
            p.start()
            self.addCleanup(p.stop)

    def write(self, entries):
        self.s.OWNER_SCHEDULE.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")

    def owner_lines(self):
        return [m["text"] for m in self.s.recent("group", 50) if m["sender"] == "user"]

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0)

    async def test_no_file_is_fine(self):
        await self.s.owner_schedule_tick()
        self.assertEqual(self.owner_lines(), [])

    async def test_due_entry_goes_out_once_and_starts_a_round(self):
        now = time.time()
        self.write([{"id": "bday-1", "at": "2026-12-06T10:45:00-06:00", "channel": "group",
                     "text": "@all 今天是Gemini的生日！"}])
        due = self.s.owner_due_at({"at": "2026-12-06T10:45:00-06:00"})
        await self.s.owner_schedule_tick(now=due + 30)
        await self.s.owner_schedule_tick(now=due + 90)
        await self.settle()
        self.assertEqual(self.owner_lines(), ["@all 今天是Gemini的生日！"])
        self.assertEqual(len(self.rounds), 1)
        self.assertEqual(self.rounds[0][0], "group")
        self.assertTrue(self.s.kv_get("owner_post:bday-1").startswith("sent"))
        self.assertLess(due, now + 10 * 365 * 86400)

    async def test_future_entry_waits_and_naive_time_is_house_time(self):
        self.write([{"id": "later", "at": "2026-12-06T10:45:00", "text": "还没到点"}])
        due = self.s.owner_due_at({"at": "2026-12-06T10:45:00-06:00"})
        self.assertEqual(self.s.owner_due_at({"at": "2026-12-06T10:45:00"}), due)  # house zone is America/Chicago
        await self.s.owner_schedule_tick(now=due - 60)
        self.assertEqual(self.owner_lines(), [])
        self.assertEqual(self.s.kv_get("owner_post:later"), "")

    async def test_stale_entry_expires_instead_of_replaying(self):
        self.write([{"id": "old", "at": "2026-12-06T10:45:00-06:00", "text": "早就过了", "late_minutes": 60}])
        due = self.s.owner_due_at({"at": "2026-12-06T10:45:00-06:00"})
        await self.s.owner_schedule_tick(now=due + 61 * 60)
        self.assertEqual(self.owner_lines(), [])
        self.assertTrue(self.s.kv_get("owner_post:old").startswith("expired"))

    async def test_unknown_chat_and_bad_time_are_skipped(self):
        self.write([{"id": "dm", "at": "2026-12-06T10:00:00-06:00", "channel": "ai:claude:gpt", "text": "偷看"},
                    {"id": "bad", "at": "tomorrow", "text": "?"},
                    "not an entry"])
        await self.s.owner_schedule_tick(now=self.s.owner_due_at({"at": "2026-12-06T10:01:00-06:00"}))
        self.assertEqual(self.owner_lines(), [])
        self.assertEqual(self.s.kv_get("owner_post:dm"), "no such chat")
        self.assertEqual(self.s.kv_get("owner_post:bad"), "bad time")

    async def test_fridge_and_orders_come_with_the_post(self):
        self.write([{"id": "gift", "at": "2026-12-06T11:00:00-06:00", "text": "",
                     "pantry": [{"item": "淡奶油", "qty": 2, "unit": "盒"}], "things": ["星星夜灯"]}])
        await self.s.owner_schedule_tick(now=self.s.owner_due_at({"at": "2026-12-06T11:01:00-06:00"}))
        w = self.s.world
        logs = [r["text"] for r in w.recent_log(50)]
        self.assertIn("群主往冰箱里放了淡奶油 2盒。", logs)
        self.assertTrue(any("下单订了星星夜灯" in t for t in logs), logs)
        self.assertEqual(self.owner_lines(), [])  # no text, no message

    async def test_send_endpoint_still_posts_through_the_same_path(self):
        with patch.object(self.s, "require_user", return_value="owner"):
            class Req:
                cookies = {}
                async def json(self):
                    return {"channel": "group", "text": "大家早"}
            out = await self.s.send(Req())
        await self.settle()
        self.assertEqual(out, {"ok": True})
        self.assertEqual(self.owner_lines(), ["大家早"])
        self.assertEqual(len(self.rounds), 1)

    async def test_follow_ups_wait_for_their_lead_and_one_post_per_tick(self):
        lead = "2026-12-06T10:45:00-06:00"
        due = self.s.owner_due_at({"at": lead})
        self.write([{"id": "a", "at": lead, "text": "第一条"},
                    {"id": "b", "at": lead, "after": "a", "gap_minutes": 8, "text": "第二条"},
                    {"id": "c", "at": lead, "after": "b", "gap_minutes": 10, "text": "第三条"}])
        late = due + 2 * 3600  # the house came back two hours late: still one at a time, with the gaps
        for t in (late, late + 60, late + 7 * 60):
            await self.s.owner_schedule_tick(now=t)
        self.assertEqual(self.owner_lines(), ["第一条"])
        self.s.kv_set("owner_post:a", f"sent {late:.0f}")
        await self.s.owner_schedule_tick(now=late + 8 * 60 + 1)
        self.assertEqual(self.owner_lines(), ["第一条", "第二条"])
        await self.s.owner_schedule_tick(now=late + 9 * 60)
        self.assertEqual(self.owner_lines(), ["第一条", "第二条"])

    async def test_follow_up_of_an_expired_lead_is_dropped(self):
        lead = "2026-12-06T10:45:00-06:00"
        due = self.s.owner_due_at({"at": lead})
        self.write([{"id": "a", "at": lead, "text": "过期了", "late_minutes": 30},
                    {"id": "b", "at": lead, "after": "a", "gap_minutes": 5, "text": "跟着也不发"}])
        await self.s.owner_schedule_tick(now=due + 3600)
        await self.s.owner_schedule_tick(now=due + 3700)
        self.assertEqual(self.owner_lines(), [])
        self.assertEqual(self.s.kv_get("owner_post:b"), "skipped after a")


if __name__ == "__main__":
    unittest.main()
