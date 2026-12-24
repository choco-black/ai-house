"""Visitors can read the public chats live but cannot send, see DMs, AI-only chats or the backstage."""
import asyncio
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


def load_server(guest=None):
    root = Path(__file__).resolve().parents[1]
    tmp = tempfile.TemporaryDirectory()
    home = Path(tmp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy(root / f, home)
    cfg = json.loads((root / "config.example.json").read_text(encoding="utf-8"))
    cfg["guest"] = guest if guest is not None else {"chat": True, "world": True, "main": True}
    (home / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    (home / "static").mkdir()
    (home / "static" / "index.html").write_text("ok", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("house_guest_test", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", AIHOUSE_CONFIG="config.json"), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, tmp


class FakeSocket:
    def __init__(self):
        self.got = []

    async def send_json(self, payload):
        self.got.append(payload)


class GuestViewTests(unittest.TestCase):
    def setUp(self):
        self.server, tmp = load_server()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(self.server.db.close)
        self.owner = TestClient(self.server.app)
        self.owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        self.guest = TestClient(self.server.app)
        self.aid = next(iter(self.server.AGENTS))

    def test_state_and_reading(self):
        s = self.guest.get("/api/state").json()
        self.assertTrue(s["guest"])
        self.assertFalse(s["authed"])
        self.assertIsNone(s["me"])
        self.assertTrue(s["agents"])
        self.server.save_message("group", self.aid, "大家好")
        self.server.save_message("dm:" + self.aid, "user", "悄悄话")
        r = self.guest.get("/api/messages?channel=group")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([m["text"] for m in r.json()["messages"]], ["大家好"])
        for ch in ("dm:" + self.aid, "ai:a:b", "self:" + self.aid):
            self.assertEqual(self.guest.get("/api/messages?channel=" + ch).status_code, 404, ch)
        self.assertEqual(self.guest.get("/api/stickers").status_code, 200)

    def test_cannot_act(self):
        for path, body in (("/api/send", {"channel": "group", "text": "hi"}),
                           ("/api/nudge", {"channel": "group", "target": self.aid}),
                           ("/api/groups", {"name": "x", "members": [self.aid]}),
                           ("/api/notes", {"text": "x"}), ("/api/pantry", {"text": "鸡蛋 1个"})):
            self.assertEqual(self.guest.post(path, json=body).status_code, 401, path)
        for path in ("/api/admin/phones", "/api/admin/mind?agent=" + self.aid, "/api/admin/diary?agent=" + self.aid,
                     "/api/admin/usage", "/api/admin/members", "/api/admin/settings", "/api/admin/stickers"):
            self.assertEqual(self.guest.get(path).status_code, 401, path)

    def test_house_side_is_readable(self):
        state = self.guest.get("/api/state").json()
        self.assertTrue(state["guest_world"])
        w = self.guest.get("/api/world")
        self.assertEqual(w.status_code, 200)
        self.assertEqual(w.json()["notes_unseen"], 0)
        self.assertIn("log", w.json())
        self.assertEqual(self.guest.get("/api/world/log?day=2026-12-01").status_code, 200)
        self.assertTrue(self.server.guest_may_hear({"type": "world"}))
        self.assertFalse(self.server.guest_may_hear({"type": "notes", "unseen": 1}))

    def test_groups_are_private_until_marked_public(self):
        gid = self.owner.post("/api/groups", json={"name": "小群", "members": [self.aid]}).json()["id"]
        self.assertEqual(self.guest.get("/api/messages?channel=" + gid).status_code, 404)
        self.assertEqual(self.guest.get("/api/channels").json()["groups"], [])
        self.owner.post("/api/groups/" + gid[2:], json={"name": "小群", "members": [self.aid], "public": True})
        self.assertEqual(self.guest.get("/api/messages?channel=" + gid).status_code, 200)
        self.assertEqual([g["id"] for g in self.guest.get("/api/channels").json()["groups"]], [gid])
        self.assertTrue(self.owner.get("/api/channels").json()["groups"][0]["public"])

    def test_live_feed_is_filtered(self):
        s = self.server
        owner_ws, guest_ws = FakeSocket(), FakeSocket()
        s.sockets.update({owner_ws, guest_ws})
        s.guest_sockets.add(guest_ws)

        async def go():
            await s.broadcast({"type": "message", "message": s.save_message("group", self.aid, "公开")})
            await s.broadcast({"type": "message", "message": s.save_message("dm:" + self.aid, self.aid, "私聊")})
            await s.broadcast({"type": "typing", "channel": "dm:" + self.aid, "agent": self.aid, "on": True})
            await s.broadcast({"type": "world"})
            await s.broadcast({"type": "notes", "unseen": 1})
            await s.broadcast({"type": "house", "house": {}})
        asyncio.run(go())
        self.assertEqual(len(owner_ws.got), 6)
        self.assertEqual([p["type"] for p in guest_ws.got], ["message", "world", "house"])
        self.assertEqual(guest_ws.got[0]["message"]["text"], "公开")


class GuestOffTests(unittest.TestCase):
    def test_off_means_house_only(self):
        server, tmp = load_server({"chat": False})
        self.addCleanup(tmp.cleanup)
        self.addCleanup(server.db.close)
        TestClient(server.app).post("/api/setup", json={"username": "owner", "password": "12345678"})
        guest = TestClient(server.app)
        self.assertFalse(guest.get("/api/state").json()["guest"])
        self.assertFalse(guest.get("/api/state").json()["guest_chat_enabled"])
        self.assertEqual(guest.get("/api/messages?channel=group").status_code, 401)
        self.assertEqual(guest.get("/api/channels").status_code, 401)
        self.assertEqual(guest.get("/api/house").status_code, 200)
        self.assertEqual(guest.get("/api/world").status_code, 401)

    def test_main_group_can_be_hidden(self):
        server, tmp = load_server({"chat": True, "main": False})
        self.addCleanup(tmp.cleanup)
        self.addCleanup(server.db.close)
        TestClient(server.app).post("/api/setup", json={"username": "owner", "password": "12345678"})
        guest = TestClient(server.app)
        self.assertFalse(guest.get("/api/channels").json()["main"])
        self.assertFalse(guest.get("/api/state").json()["guest_main_visible"])
        self.assertEqual(guest.get("/api/messages?channel=group").status_code, 404)


if __name__ == "__main__":
    unittest.main()
