"""后台 → 成员管理: add, edit and remove members from the page; keys go to .env only; avatars and stickers upload.
Offline: every member runs on the mock provider."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
FAKE_KEY = "test-not-a-real-key-ABCD1234"


def load():
    temp = tempfile.TemporaryDirectory()
    home = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(ROOT / f, home)
    shutil.copytree(ROOT / "personas", home / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["agents"] = cfg["agents"][:3]
    cfg["shared_rooms"], cfg["close_groups"] = [], {"groups": []}
    for a in cfg["agents"]:
        a["provider"] = "mock"
    cfg["autonomy"]["enabled"] = False
    (home / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("house_members_test", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", AIHOUSE_CONFIG="config.json"), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, temp, home


NEW = {"id": "momo", "new": True, "name": "Momo", "emoji": "🍑", "color": "#ff8899", "aliases": "桃子，momo酱",
       "interests": "甜点, 猫", "persona": "你是 Momo，一只爱吃桃子的猫娘。说话软软的。", "provider": "mock", "welcome": False,
       "sleep": [23, 7.5], "habits": {"working": 1, "gaming": 2, "relaxing": 3, "exercising": 0}}


class Members(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, temp, cls.home = load()
        cls.addClassCleanup(temp.cleanup)
        cls.addClassCleanup(cls.s.db.close)
        cls.env = patch.dict("os.environ", {})
        cls.env.start()
        cls.addClassCleanup(cls.env.stop)
        cls.owner = TestClient(cls.s.app)
        cls.owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        cls.s.ensure_ai_group()
        cls.s.refresh_house()

    def config(self):
        return (self.home / "config.json").read_text(encoding="utf-8")

    def test_1_strangers_cannot_touch_anything(self):
        guest = TestClient(self.s.app)
        for path in ("/api/admin/members", "/api/admin/settings", "/api/admin/stickers"):
            self.assertEqual(guest.get(path).status_code, 401, path)
        for path in ("/api/admin/member", "/api/admin/quick", "/api/admin/settings", "/api/admin/member/claude/remove",
                     "/api/admin/member/claude/test", "/api/admin/sticker/remove"):
            self.assertEqual(guest.post(path, json={}).status_code, 401, path)
        self.assertEqual(guest.post("/api/admin/avatar/claude", content=PNG, headers={"Content-Type": "image/png"}).status_code, 401)
        self.assertEqual(guest.post("/api/admin/sticker?label=x", content=PNG, headers={"Content-Type": "image/png"}).status_code, 401)

    def test_2_add_member_and_key_stays_out_of_config(self):
        s = self.s
        r = self.owner.post("/api/admin/member", json=dict(NEW, provider="api", base_url="https://example.invalid/v1",
                                                            light="some-model", api_key=FAKE_KEY))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(FAKE_KEY, r.text)                      # never echoed back
        self.assertNotIn(FAKE_KEY, self.config())               # never in config.json
        self.assertIn(f"AIHOUSE_MOMO_API_KEY={FAKE_KEY}", (self.home / ".env").read_text(encoding="utf-8"))
        listed = self.owner.get("/api/admin/members")
        self.assertNotIn(FAKE_KEY, listed.text)
        momo = next(m for m in listed.json()["members"] if m["id"] == "momo")
        self.assertTrue(momo["key_set"] and momo["ready"])
        self.assertEqual(momo["key_tail"], FAKE_KEY[-4:])
        self.assertEqual(momo["aliases"], ["桃子", "momo酱"])
        self.assertIn("momo", s.AGENTS)
        self.assertEqual(s.resolve_agent("桃子"), "momo")
        self.assertIn("room:momo", s.ROOM_NAME)
        self.assertIn("momo", s.house)
        self.assertIn("你是 Momo", (s.DATA_DIR / "personas" / "momo.md").read_text(encoding="utf-8"))
        self.assertIn("momo", json.loads(s.db.execute("SELECT members FROM groups WHERE has_user=0").fetchone()["members"]))
        self.assertIn("Momo", s.world_prompt())
        self.assertIn("momo", [a["id"] for a in self.owner.get("/api/state").json()["agents"]])

    def test_3_bad_input_is_refused(self):
        for body in (dict(NEW, id="Bad Id"), dict(NEW, id="user"), dict(NEW, id="momo"), dict(NEW, id="nana", name=""),
                     dict(NEW, id="nana", name="Claude"), dict(NEW, id="nana", name="Nana", persona=""),
                     dict(NEW, id="nana", name="Nana", provider="telepathy"),
                     dict(NEW, id="nana", name="Nana", extra="{not json"),
                     dict(NEW, id="nana", name="Nana", provider="api", base_url="ftp://x"),
                     dict(NEW, id="nana", name="Nana", key_env="PATH", api_key="x" * 20)):
            self.assertEqual(self.owner.post("/api/admin/member", json=body).status_code, 400, body)
        self.assertNotIn("nana", self.s.AGENTS)

    def test_4_edit_test_and_demo_mode(self):
        r = self.owner.post("/api/admin/member", json=dict(NEW, new=False, name="Momo酱", provider="mock",
                                                            extra={"games": ["猫咪后院"]}))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.s.AGENTS["momo"]["name"], "Momo酱")
        self.assertEqual(self.s.AGENTS["momo"]["games"], ["猫咪后院"])
        t = self.owner.post("/api/admin/member/momo/test", json={}).json()
        self.assertTrue(t["ok"] and t["text"], t)
        self.assertEqual(self.owner.post("/api/admin/quick", json={"provider": "mock"}).status_code, 200)
        self.assertTrue(all(a["provider"] == "mock" for a in self.s.AGENTS.values()))
        self.assertFalse(self.owner.get("/api/state").json()["needs_models"])

    def test_5_avatar_and_stickers(self):
        up = lambda url, data=PNG, kind="image/png": self.owner.post(url, content=data, headers={"Content-Type": kind})
        self.assertEqual(up("/api/admin/avatar/momo").status_code, 200)
        self.assertTrue((self.home / "avatars" / "momo.png").is_file())
        self.assertEqual(self.owner.get("/avatar/momo").status_code, 200)
        self.assertEqual(up("/api/admin/avatar/user").status_code, 200)
        self.assertEqual(up("/api/admin/avatar/nobody").status_code, 404)
        self.assertEqual(up("/api/admin/avatar/momo", b"<svg onload=alert(1)>", "image/svg+xml").status_code, 400)
        self.assertEqual(up("/api/admin/avatar/momo", b"not a png", "image/png").status_code, 400)
        self.assertEqual(up("/api/admin/avatar/momo", PNG + b"0" * (4 * 1024 * 1024)).status_code, 413)
        r = up("/api/admin/sticker?owner=momo&label=" + "../../开心")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["file"], "momo/开心.png")          # the path pieces are gone
        self.assertTrue((self.home / "stickers" / "momo" / "开心.png").is_file())
        self.assertEqual(up("/api/admin/sticker?label=无语").json()["file"], "无语.png")
        self.assertEqual(up("/api/admin/sticker?owner=ghost&label=x").status_code, 404)
        self.assertEqual(up("/api/admin/sticker?label=...").status_code, 400)
        self.assertEqual(self.s.sticker_index("momo")["Momo酱开心"], "momo/开心.png")
        packs = self.owner.get("/api/admin/stickers").json()["packs"]
        self.assertEqual([x["label"] for x in packs["momo"]], ["开心"])
        self.assertEqual(self.owner.post("/api/admin/sticker/remove", json={"file": "../server.py"}).status_code, 404)
        self.assertEqual(self.owner.post("/api/admin/sticker/remove", json={"file": "无语.png"}).status_code, 200)
        self.assertFalse((self.home / "stickers" / "无语.png").exists())
        self.assertTrue(any((self.home / "data" / "removed" / "stickers").iterdir()))

    def test_6_settings(self):
        body = {"owner_intro": "群主叫小明，是个画画的。", "timezone": "Asia/Tokyo", "autonomy": False, "max_events_per_day": 3,
                "world": True, "guest_chat": True, "guest_world": False, "sticker_chance": 0.5, "context_messages": 30, "helper": "momo"}
        r = self.owner.post("/api/admin/settings", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn("群主叫小明", self.s.world_prompt())
        self.assertTrue(self.s.guest_on())
        self.assertEqual(self.s.helper_agent()["id"], "momo")
        self.assertEqual(json.loads(self.config())["timezone"], "Asia/Tokyo")
        self.assertEqual(self.owner.post("/api/admin/settings", json=dict(body, timezone="Mars/Olympus")).status_code, 400)
        self.owner.post("/api/admin/settings", json=dict(body, guest_chat=False, helper=""))
        self.assertFalse(self.s.guest_on())

    def test_7_moving_out_keeps_the_history(self):
        s = self.s
        s.save_message("group", "momo", "我先搬走啦")
        self.assertEqual(self.owner.post("/api/admin/member/momo/remove", json={}).status_code, 200)
        self.assertNotIn("momo", s.AGENTS)
        self.assertNotIn("momo", s.house)
        self.assertNotIn('"momo"', self.config())
        self.assertEqual(s.speaker("momo"), "Momo酱")               # old messages still have a name
        self.assertIn("Momo酱: 我先搬走啦", s.fmt_history(s.recent("group", 5)))
        self.assertEqual(self.owner.get("/api/state").json()["former"], {"momo": "Momo酱"})
        self.assertFalse((self.home / "personas" / "momo.md").exists())
        self.assertTrue(any((self.home / "data" / "removed").glob("momo-*/momo.md")))
        self.assertEqual(self.owner.get("/api/messages?channel=dm:momo").status_code, 404)
        for aid in list(s.AGENTS)[:-1]:
            self.assertEqual(self.owner.post(f"/api/admin/member/{aid}/remove", json={}).status_code, 200)
        last = next(iter(s.AGENTS))
        self.assertEqual(self.owner.post(f"/api/admin/member/{last}/remove", json={}).status_code, 400)  # someone stays


if __name__ == "__main__":
    unittest.main()
