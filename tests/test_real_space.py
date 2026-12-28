"""Tests for pure real-space mode (world.life_sim=False), house_intro, and settings round-trip."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]


def load(life_sim=False):
    temp = tempfile.TemporaryDirectory()
    tmp = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copyfile(ROOT / f, tmp / f)
    shutil.copytree(ROOT / "personas", tmp / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["timezone"] = "Asia/Shanghai"
    cfg.setdefault("world", {})["life_sim"] = life_sim
    (tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (tmp / "static").mkdir()
    spec = importlib.util.spec_from_file_location("aihouse_real_space", tmp / "server.py")
    server = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(tmp))
    try:
        with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", {"AIHOUSE_CONFIG": "config.json"}):
            spec.loader.exec_module(server)
    finally:
        sys.path.remove(str(tmp))
    return server, temp


class RealSpaceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, self.temp = load(life_sim=False)
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.s.db.close)

    async def test_fake_life_generators_are_noops(self):
        s = self.s
        w = s.world
        self.assertFalse(w.life_sim_enabled())
        s.house["deepseek"] = {"room": "game", "status": "gaming", "until": 9999999999.0}
        s.house["grok"] = {"room": "living", "status": "exercising", "until": 9999999999.0}
        before = s.db.execute("SELECT COUNT(*) FROM world_log").fetchone()[0]
        w.maybe_game()
        w.maybe_workout()
        w.maybe_snack()
        w.deliveries()
        await w.maybe_meal()
        await w.maybe_shopping()
        await w.maybe_propose()
        await w.finish_cooking()
        await w.outing_tick()
        await w.plans_tick()
        after = s.db.execute("SELECT COUNT(*) FROM world_log").fetchone()[0]
        self.assertEqual(before, after)

    def test_refresh_house_excludes_gaming_and_exercising(self):
        s = self.s
        with patch.object(s, "asleep", return_value=False):
            for _ in range(40):
                s.house.clear()
                s.refresh_house()
                for st in s.house.values():
                    self.assertNotIn(st["status"], ("gaming", "exercising"))

    def test_prompts_and_brief_use_real_space_content(self):
        s = self.s
        w = s.world
        w.log("game", ["deepseek"], "DeepSeek 新下载了《幻兽帕鲁》。")
        w.log("browse", ["gpt"], "GPT 闲着没事查了查维基百科：ChatGPT")
        prompt = s.build_prompt(s.AGENTS["deepseek"], "group", [])
        self.assertNotIn("[做饭", prompt)
        self.assertNotIn("[出门", prompt)
        self.assertNotIn("[健身", prompt)
        self.assertNotIn("冰箱和柜子里有", prompt)
        self.assertNotIn("幻兽帕鲁", prompt)
        self.assertIn("ChatGPT", prompt)
        self.assertIn("[查维基", prompt)
        self.assertIn("[便签", prompt)
        self.assertIn("[记住", prompt)
        self.assertIn("不要编造没做过的活动", prompt)
        imp = s.impulse_prompt()
        self.assertIn("不要编造你没有做过的事", imp)
        self.assertNotIn("做饭", imp)

    async def test_apply_actions_blocks_fake_life_keeps_real(self):
        s = self.s
        w = s.world
        with patch.object(w, "cook_now", new_callable=AsyncMock) as cook_mock, \
             patch.object(w, "go_out", new_callable=AsyncMock) as out_mock:
            await s.apply_actions(
                s.AGENTS["deepseek"], "group",
                [
                    ("做饭", "蛋炒饭", ""),
                    ("出门", "爬山", ""),
                    ("便签", "记得查一下新文档", ""),
                    ("记住", "GPT", "：回答很稳"),
                ],
                0,
            )
            cook_mock.assert_not_awaited()
            out_mock.assert_not_awaited()
        notes = w.notes()
        self.assertTrue(any("记得查一下新文档" in n["text"] for n in notes))
        rels = w.relations("deepseek")
        self.assertTrue(any(r["name"] == "GPT" and "回答很稳" in r["text"] for r in rels))

    async def test_settings_round_trip_house_intro_and_life_sim(self):
        s = self.s
        view = s.settings_view()
        self.assertFalse(view["life_sim"])
        self.assertIn("house_intro_default", view)

        req = MagicMock()
        req.json = AsyncMock(return_value={
            "owner_intro": "屋主是 chocoblack",
            "house_intro": "这是自定义真实空间说明",
            "timezone": "Asia/Shanghai",
            "autonomy": True,
            "max_events_per_day": 8,
            "world": True,
            "life_sim": False,
            "guest_chat": False,
            "guest_world": True,
            "sticker_chance": 0.2,
            "context_messages": 40,
            "think_mode": "conservative",
            "helper": "deepseek",
        })
        with patch.object(s, "require_user", return_value=None), \
             patch.object(s, "push_house", new_callable=AsyncMock):
            res = await s.admin_settings_save(req)
        self.assertEqual(res["house_intro"], "这是自定义真实空间说明")
        self.assertFalse(res["life_sim"])
        self.assertIn("这是自定义真实空间说明", s.world_prompt())
