"""House life: cooked dishes, outings and plans, workouts. Offline: the narrator is mocked."""
import asyncio
import importlib.util
import json
import shutil
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]


# The painters of the default cast, as in docs/config.md (photos are off unless config.json lists painters).
PAINTERS_ON = {"photos": {"painters": {
    "gemini": {"provider": "gemini_image", "key_env": "GEMINI_API_KEY", "models": ["m"], "usd_per_image": 0.034,
               "monthly_cap_usd": 1.5, "daily_max": 1, "account_stop_usd": 6.0, "last_resort": True},
    "seedream": {"provider": "ark_image", "key_env": "ARK_API_KEY", "models": ["m"], "usd_per_image": 0.03,
                 "monthly_cap_usd": 3.0},
    "gpt": {"provider": "openai_image", "key_env": "OPENAI_API_KEY", "models": ["m"], "usd_per_image": 0.05,
            "monthly_cap_usd": 2.0}}}}


def load(extra=None):
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(ROOT / f, home)
    shutil.copytree(ROOT / "personas", home / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["guest"] = {"chat": True, "world": True}
    cfg["timezone"] = "America/Chicago"
    cfg.update(extra or {})
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("house_life_test", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", AIHOUSE_CONFIG="config.json"), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, temp


class HouseLife(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load()
        self.w = self.s.world
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        for p in (patch.object(self.s, "asleep", return_value=False), patch.object(self.s, "start_talk", new=AsyncMock()),
                  patch.object(self.s, "push_house", new=AsyncMock()), patch.object(self.s, "broadcast", new=AsyncMock())):
            p.start()
            self.addCleanup(p.stop)
        self.w.energy.update({a: 70.0 for a in self.s.AGENTS})
        self.tz = ZoneInfo(self.s.CFG["timezone"])

    def logs(self, kind=None):
        return [r["text"] for r in self.w.recent_log(500) if kind is None or r["kind"] == kind]

    async def settle(self):
        for _ in range(5):
            await asyncio.sleep(0)

    # ------------------------------------------------------------ dishes
    async def test_cooked_dish_goes_on_the_table_and_the_rest_stays(self):
        w = self.w
        answer = {"mode": "cook", "cooks": ["GPT"], "dishes": [{"name": "番茄炒蛋", "qty": 2, "unit": "盘"}], "leftovers": [],
                  "tools": ["灶台", "炒锅"], "used": [{"item": "鸡蛋", "qty": 3}, {"item": "番茄", "qty": 2}], "note": "多放了一勺糖"}
        with patch.object(w, "narrate", new=AsyncMock(return_value=answer)):
            await w.run_meal("午饭", ["gpt", "claude"])
        c = w.cooking()
        self.assertEqual(c["cooks"], ["gpt"])
        self.assertEqual(c["specs"][0]["unit"], "盘")
        c["until"] = time.time() - 1
        self.s.kv_set("cooking", json.dumps(c, ensure_ascii=False))
        with patch.object(w, "roll_quality", return_value=3):
            await w.finish_cooking()
        table = w.dishes("table")
        self.assertEqual([d["name"] for d in table], ["番茄炒蛋"])
        d = table[0]
        self.assertEqual(w.QUALITY[d["quality"]], "好吃")
        self.assertLess(d["qty"], 2)   # two people ate from it
        self.assertGreater(d["qty"], 0.5)  # 2 盘 is 5 portions: plenty left
        self.assertEqual(set(json.loads(d["eaten"])), {"gpt", "claude"})
        line = self.logs("meal")[-1]
        self.assertIn("番茄炒蛋（好吃）出锅了", line)
        self.assertIn("桌上还剩番茄炒蛋", line)
        self.assertEqual(self.s.house["claude"]["status"], "eating")
        self.assertEqual(w.practice("gpt")["番茄炒蛋"], 1)

    async def test_a_ruined_dish_waits_for_its_cook(self):
        w = self.w
        did = w.add_dish("红烧鱼", 1, "盘", 0, ["grok"], "烧焦了")
        full, fill, done, sick = w.eat_meal(["claude", "gpt"], [did])
        self.assertEqual(w.dish(did)["qty"], 1)
        self.assertEqual(full["claude"], 0)
        w.did("grok", "红烧鱼 一口", eating=True)
        self.assertLess(w.dish(did)["qty"], 1)

    async def test_table_fridge_bin_and_freshness(self):
        w, now = self.w, time.time()
        did = w.add_dish("红烧肉", 1, "盘", 3, ["gpt"])
        self.assertEqual(w.fresh(w.dish(did)), "刚出锅")
        w.dish_action("claude", "fridge", "红烧肉 留给Grok")
        d = w.dish(did)
        self.assertEqual((d["place"], d["for_whom"]), ("fridge", "grok"))
        self.assertIn("Claude把桌上剩的红烧肉（1盘）收进了冰箱，留给Grok。", self.logs("dish"))
        for hours, label in ((10, "新鲜"), (30, "隔夜"), (50, "快不行了"), (70, "坏了")):
            w._set(did, wear=0, wear_at=now - hours * 3600)
            self.assertEqual(w.fresh(w.dish(did)), label, hours)
        w._set(did, wear=0, wear_at=now - 30 * 3600)
        w.dish_action("gpt", "table", "#%d" % did)
        d = w.dish(did)
        self.assertEqual(d["place"], "table")
        self.assertIn("用微波炉热了热", self.logs("dish")[-1])
        self.assertEqual(w.fresh(d), "放久了")  # moving it keeps the wear; on the table the same wear reads 放久了
        w._set(did, wear=10, wear_at=time.time() - 3 * 3600)  # three hours on the table count 4.5 times
        self.assertEqual(w.fresh(w.dish(did)), "放久了")
        w.dish_action("deepseek", "toss", "红烧肉 太油了")
        d = w.dish(did)
        self.assertEqual(d["status"], "tossed")
        self.assertIn("太油了", self.logs("dish")[-1])
        self.assertTrue(any("你做的红烧肉被DeepSeek倒了" in x for x in w.heard_news("gpt")))
        self.assertTrue(any("留给你的红烧肉被DeepSeek倒了" in x for x in w.heard_news("grok")))

    async def test_eating_a_dish_kept_for_someone_else(self):
        w = self.w
        did = w.add_dish("可乐鸡翅", 1, "盘", 4, ["claude"], place="fridge")
        w.dish_action("gpt", "fridge", "可乐鸡翅 留给Claude")
        w.did("grok", "可乐鸡翅 全部", eating=True)
        self.assertEqual(w.dish(did)["status"], "gone")
        self.assertIn("Grok把留给Claude的可乐鸡翅热了热吃光了。", self.logs("dish"))
        self.assertTrue(any("留给你的可乐鸡翅被Grok吃光了" in x for x in w.heard_news("claude")))
        self.assertIn("留给你的可乐鸡翅被Grok吃光了", w.mind("claude"))

    async def test_spoiled_food_can_upset_a_stomach(self):
        w = self.w
        did = w.add_dish("番茄炒蛋", 1, "盘", 2, ["deepseek"], place="fridge")
        w._set(did, wear=0, wear_at=time.time() - 80 * 3600)
        with patch.object(w.random, "random", return_value=0.0):
            w.did("grok", "番茄炒蛋 半盘", eating=True)
            await self.settle()
        self.assertEqual(self.s.house["grok"]["status"], "unwell")
        self.assertTrue(w.unwell("grok"))
        self.assertTrue(any("肚子不舒服，回房躺着了" in x for x in self.logs("dish")))
        self.assertLess(w.energy["grok"], 50)
        self.s.refresh_house()
        self.assertEqual(self.s.house["grok"]["status"], "unwell")  # stays lying down
        self.s.CFG["world"]["dishes"]["sick"] = False
        self.s.house["gpt"] = {"room": "living", "status": "relaxing", "until": 0}
        with patch.object(w.random, "random", return_value=0.0):
            w.did("gpt", "番茄炒蛋 一口", eating=True)
            await self.settle()
        self.assertNotEqual(self.s.house["gpt"]["status"], "unwell")

    async def test_leftovers_are_served_and_takeout_can_leave_some(self):
        w = self.w
        did = w.add_dish("咖喱", 1, "锅", 3, ["kimi"], place="fridge")
        answer = {"mode": "leftovers", "leftovers": [did]}
        with patch.object(w, "narrate", new=AsyncMock(return_value=answer)):
            await w.run_meal("晚饭", ["claude", "gpt"])
        d = w.dish(did)
        self.assertEqual(d["place"], "table")
        self.assertLess(d["qty"], 1)
        self.assertIn("把剩菜咖喱热了热吃了", self.logs("meal")[-1])
        await w.takeout_now("deepseek", "披萨")
        self.assertIn("DeepSeek点了外卖，披萨（", self.logs("meal")[-1])
        row = self.s.db.execute("SELECT origin, quality FROM dishes WHERE name='披萨'").fetchone()
        self.assertEqual(row["origin"], "外卖")
        self.assertGreater(row["quality"], 0)  # takeout never comes out 黑暗料理

    def test_cooking_traits(self):
        w = self.w
        w.random.seed(7)
        def spread(aid, n=3000):
            qs = [w.roll_quality([aid], "番茄炒蛋") for _ in range(n)]
            return qs.count(0) / n, qs.count(4) / n, sum(qs) / n
        grok, gpt = spread("grok"), spread("gpt")
        self.assertGreater(grok[0], 2 * gpt[0])    # Grok burns more
        self.assertGreater(grok[1], 3 * gpt[1])    # and has more 绝世美味
        self.assertLess(gpt[0], 0.07)
        new = spread("qwen")
        self.s.kv_set("cooked:qwen", json.dumps({"_total": 30}))
        later = spread("qwen")
        self.assertGreater(later[2], new[2] + 0.3)  # practice pays off fast for Qwen
        self.assertLess(later[0], new[0])
        rice = sum(w.roll_quality(["deepseek"], "蛋炒饭") for _ in range(2000)) / 2000
        other = sum(w.roll_quality(["deepseek"], "清炒青菜") for _ in range(2000)) / 2000
        self.assertGreater(rice, other)

    # ------------------------------------------------------------ outings and plans
    def test_parse_when(self):
        w, tz = self.w, self.tz
        now = datetime(2026, 12, 9, 10, 0, tzinfo=tz)  # a Wednesday
        at = lambda text, kid: w.parse_when(text, kid, now)
        hm = lambda ts: datetime.fromtimestamp(ts, tz).strftime("%m-%d %H:%M")
        self.assertEqual(hm(at("明天早上9点爬山", "hike")), "12-10 09:00")
        self.assertEqual(hm(at("周六下午三点半看电影", "movie")), "12-12 15:30")
        self.assertEqual(hm(at("今晚八点", "movie")), "12-09 20:00")
        self.assertEqual(hm(at("9点 爬山", "hike")), "12-10 09:00")  # already past today: tomorrow
        self.assertEqual(hm(at("3点去公园", "park")), "12-09 15:00")
        self.assertEqual(hm(at("看电影", "movie")), "12-09 19:30")
        self.assertEqual(hm(at("周末爬山", "hike")), "12-12 08:30")
        self.assertAlmostEqual(at("半小时后去喝咖啡", "cafe"), now.timestamp() + 1800)
        self.assertIsNone(at("今天早上8点", "hike"))
        self.assertEqual(hm(at("13号晚上去看流星雨", "stars")), "12-13 19:30")
        self.assertEqual(hm(at("12月13日晚上11点看星星", "stars")), "12-13 23:00")
        self.assertIsNone(at("25号去看展", "museum"))  # too far ahead

    async def test_go_out_closed_hours_and_joining(self):
        w, s = self.w, self.s
        with patch.object(s, "house_now", return_value=datetime(2026, 12, 9, 3, 0, tzinfo=self.tz)):
            await w.go_out("grok", "爬山")
        self.assertEqual(w.outings(), [])
        self.assertIn("Grok想去爬山，可是这个点上不了山。", self.logs("outing"))
        with patch.object(s, "house_now", return_value=datetime(2026, 12, 9, 16, 0, tzinfo=self.tz)), \
                patch.object(w, "narrate", new=AsyncMock(return_value={"happened": "Claude非要给每只鸭子拍照。", "post": "鸭子好多",
                                                                         "bring": [{"item": "糖炒栗子", "qty": 1, "unit": "袋"}]})):
            await w.go_out("claude", "去公园散步")
            await w.go_out("gpt", "一起去公园")
        o = w.outings()[0]
        self.assertEqual((o["kind"], o["people"]), ("park", ["claude", "gpt"]))
        self.assertIn("GPT也跟着去公园散步了。", self.logs("outing"))
        s.refresh_house()
        self.assertEqual((s.house["claude"]["room"], s.house["claude"]["status"]), ("out", "outing"))
        pub = {a["id"]: a for a in s.house_public()["agents"]}
        self.assertEqual(pub["claude"]["activity"], "park")
        self.assertEqual(pub["grok"]["activity"], "")
        self.assertIn("你现在在外面公园散步，和GPT一起", w.mind("claude"))
        self.assertIn("现在在外面：Claude、GPT在公园散步", w.brief())
        lst = w.outings()
        lst[0]["until"] = time.time() - 1
        w.save_outings(lst)
        await w.outing_tick()
        self.assertEqual(w.outings(), [])
        self.assertNotIn("claude", s.away)
        back = self.logs("outing")[-1]
        self.assertIn("Claude、GPT公园散步回来了。Claude非要给每只鸭子拍照。", back)
        self.assertIn("糖炒栗子", back)
        self.assertTrue(any(p["item"] == "糖炒栗子" for p in w.pantry()))

    async def test_plan_accept_flake_and_go(self):
        w, s = self.w, self.s
        w.make_plan("claude", "爬山 明天早上9点 GPT Grok")
        p = w.plans()[0]
        self.assertEqual(p["invited"], ["gpt", "grok"])
        self.assertIn(f"Claude约GPT、Grok明天 09:00爬山（#{p['id']}）。", self.logs("plan"))
        w.answer_plan("gpt", f"#{p['id']}", True)
        w.answer_plan("grok", "好呀", True)  # no number: the latest plan she was asked to
        self.assertEqual(w.plans()[0]["yes"], ["gpt", "grok"])
        self.assertIn("Grok答应了Claude约的明天 09:00爬山。", self.logs("plan"))
        self.assertIn("答应了：GPT、Grok", w.brief())
        self.assertIn("你答应了", w.mind("gpt"))
        w.make_plan("gemini", "明天早上爬山")  # same plan: she joins it
        self.assertEqual(len(w.plans()), 1)
        self.assertIn("gemini", w.plans()[0]["yes"])
        s.db.execute("UPDATE plans SET at=? WHERE id=?", (time.time() - 60, p["id"]))
        asleep = lambda a, now=None: a == "grok"
        with patch.object(s, "asleep", side_effect=asleep), patch.object(w.random, "random", return_value=0.9), \
                patch.object(w, "narrate", new=AsyncMock(return_value={})):
            await w.plans_tick()
        o = w.outings()[0]
        self.assertEqual(o["kind"], "hike")
        self.assertEqual(sorted(o["people"]), ["claude", "gemini", "gpt"])
        self.assertTrue(any("Grok答应了却睡过头了，放了鸽子" in x for x in self.logs("plan")))
        self.assertEqual(w.plans(), [])

    async def test_saying_no_late_tells_the_organizer(self):
        w = self.w
        w.make_plan("gpt", "看电影 一会儿 Grok")
        p = w.plans()[0]
        w.answer_plan("grok", f"#{p['id']}", True)
        w.answer_plan("grok", f"#{p['id']} 突然想打游戏", False)
        self.assertIn("Grok临时说", self.logs("plan")[-1])
        self.assertTrue(any("突然想打游戏" in x for x in w.heard_news("gpt")))
        w.cancel_plan("gpt", f"{p['id']}")
        self.assertEqual(w.plans(), [])

    async def test_eating_out_counts_as_the_meal(self):
        w, s = self.w, self.s
        s.away["claude"] = time.time() + 3600
        w.save_outings([{"id": 1, "kind": "eatout", "what": "火锅", "by": "claude", "people": ["claude"], "left": time.time(),
                         "until": time.time() + 3600, "post_at": time.time() + 9999, "post": False, "plan": 0, "story": {}, "shop": ""}])
        with patch.object(s, "house_now", return_value=datetime(2026, 12, 9, 13, 30, tzinfo=self.tz)), \
                patch.object(w, "narrate", new=AsyncMock(return_value={})):
            await w.maybe_meal()
        self.assertIn("Claude在外面下馆子，算是吃过午饭了。", self.logs("meal"))
        self.assertFalse(any("Claude没来吃" in x for x in self.logs("meal")))

    # ------------------------------------------------------------ workouts, games, actions
    async def test_workout_and_game_log(self):
        w, s = self.w, self.s
        w.workout("grok", "打拳")
        self.assertEqual(s.house["grok"]["status"], "exercising")
        self.assertIn("Grok去健身了：打拳。", self.logs("workout"))
        self.assertIn("你今天刚练过", w.mind("grok"))
        self.assertGreater(w.appetite("grok"), 1.2 * 0.85 * 1.2)
        s.house.clear()
        w.random.seed(3)
        for i in range(12):  # twelve gaming sessions in a row log a few lines, not twelve
            s.house["deepseek"] = {"room": "game", "status": "gaming", "until": 1000 + i}
            w.maybe_game()
        self.assertLessEqual(len([x for x in self.logs("game") if x.startswith("DeepSeek")]), 5)

    def test_new_actions_parse(self):
        said, acts = self.s.parse_actions("好呀\n[约 爬山 周六早上9点 GPT]\n[答应 3]\n[不去 3 太困了]\n[取消 3]\n"
                                          "[收菜 番茄炒蛋 留给Claude]\n[热菜 红烧肉]\n[倒掉 番茄炒蛋 坏了]\n[出门 去公园]\n[健身 跑步机]")
        self.assertEqual(said, "好呀")
        self.assertEqual([a[0] for a in acts], ["约", "答应", "不去", "取消", "收菜", "热菜", "倒掉", "出门", "健身"])

    def test_owner_eats_from_a_dish(self):
        """The owner clicks 吃 on a dish."""
        s, w = self.s, self.w
        me, gpt, claude, ds = s.USER_NAME, s.AGENTS["gpt"]["name"], s.AGENTS["claude"]["name"], s.AGENTS["deepseek"]["name"]
        did = w.add_dish("番茄炒蛋", 1.0, "盘", 3, ["gpt"])
        owner = TestClient(s.app)
        owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        guest = TestClient(s.app)
        self.assertEqual(guest.get("/api/world").json()["dishes"][0]["left"], 2.5)   # a 盘 is two and a half servings
        self.assertEqual(guest.post("/api/dishes", json={"id": did, "to": "eat", "amount": "all"}).status_code, 401)
        self.assertEqual(owner.post("/api/dishes", json={"id": did, "to": "eat", "amount": "lots"}).status_code, 400)
        r = owner.post("/api/dishes", json={"id": did, "to": "eat", "amount": "portion"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["dishes"][0]["qty"], 0.6)
        self.assertIn(f"{me}吃了0.4盘番茄炒蛋（{gpt}做的，好吃），还剩0.6盘。", self.logs("dish"))
        self.assertEqual(json.loads(w.dish(did)["eaten"]), {"user": 1.0})
        self.assertTrue(w.heard_news("gpt")[-1].endswith(f"你做的番茄炒蛋被{me}吃了0.4盘"))
        owner.post("/api/dishes", json={"id": did, "to": "eat", "amount": "bite"})
        self.assertIn(f"{me}尝了一口番茄炒蛋（{gpt}做的，好吃）。", self.logs("dish"))
        self.assertEqual(w.dish(did)["qty"], 0.54)
        news = [n for n in w.heard_news("gpt") if "番茄炒蛋" in n]
        self.assertEqual(len(news), 1)                                  # one line per dish, kept up to date
        self.assertTrue(news[0].endswith(f"被{me}吃了0.5盘"))
        self.assertEqual(w.energy["gpt"], 70.0)                         # nothing happens to anyone's energy or status
        self.assertEqual(owner.post("/api/dishes", json={"id": did, "to": "eat", "amount": "all"}).status_code, 200)
        self.assertIn(f"{me}把番茄炒蛋（{gpt}做的，好吃）吃光了。", self.logs("dish"))
        gone = w.dish(did)
        self.assertEqual((gone["status"], gone["end_how"], gone["end_by"], gone["qty"]), ("gone", "吃光了", "user", 0))
        self.assertTrue(w.heard_news("gpt")[-1].endswith(f"你做的番茄炒蛋被{me}吃光了"))
        self.assertEqual(owner.post("/api/dishes", json={"id": did, "to": "eat", "amount": "bite"}).status_code, 404)
        self.s.start_talk.assert_not_called()                           # nobody is prompted to speak
        # kept for someone else, out of the fridge, gone off: heated, she hears about it, the log notes the stomach
        kept = w.add_dish("红烧肉", 1.0, "碗", 2, ["claude"], place="fridge")
        w._set(kept, for_whom="deepseek", wear=50.0)
        with patch.object(w, "has", return_value=True), patch.object(w, "roll_sick", return_value=True):
            owner.post("/api/dishes", json={"id": kept, "to": "eat", "amount": "bite"})
        self.assertIn(f"{me}热了热尝了一口留给{ds}的红烧肉（{claude}做的，家常，快不行了），吃完肚子有点不舒服。", self.logs("dish"))
        self.assertTrue(w.heard_news("deepseek")[-1].endswith(f"留给你的红烧肉被{me}尝了一口"))
        self.assertTrue(w.heard_news("claude")[-1].endswith(f"你做的红烧肉被{me}尝了一口"))
        self.assertEqual(w.dish(kept)["qty"], 0.85)
        # a serving that would leave less than a quarter serving finishes the dish; a ruined dish can be eaten too
        last = w.add_dish("蛋炒饭", 0.45, "盘", 0, ["grok"])
        owner.post("/api/dishes", json={"id": last, "to": "eat", "amount": "portion"})
        self.assertEqual(w.dish(last)["status"], "gone")
        self.assertIn(f"{me}把蛋炒饭（{s.AGENTS['grok']['name']}做的，黑暗料理）吃光了。", self.logs("dish"))

    def test_api(self):
        s, w = self.s, self.w
        did = w.add_dish("番茄炒蛋", 0.9, "盘", 3, ["gpt"])
        owner = TestClient(s.app)
        owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        guest = TestClient(s.app)
        data = guest.get("/api/world").json()
        self.assertEqual(data["dishes"][0]["name"], "番茄炒蛋")
        self.assertEqual(data["dishes"][0]["quality"], "好吃")
        self.assertIn("plans", data)
        self.assertEqual(guest.post("/api/dishes", json={"id": did, "to": "toss"}).status_code, 401)
        r = owner.post("/api/dishes", json={"id": did, "to": "fridge"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(w.dish(did)["place"], "fridge")
        self.assertEqual(owner.post("/api/dishes", json={"id": 999, "to": "toss"}).status_code, 404)
        self.assertIn(f"{s.USER_NAME}把桌上剩的番茄炒蛋（0.9盘）收进了冰箱。", self.logs("dish"))


if __name__ == "__main__":
    unittest.main()
