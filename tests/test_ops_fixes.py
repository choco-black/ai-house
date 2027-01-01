import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import habitat
import server
import world


class TestOpsFixes(unittest.TestCase):
    def test_format_opencode_error_nested_messages(self):
        nested = {"type": "error", "data": {"message": "Upstream quota exceeded"}}
        self.assertEqual(server._format_opencode_error(nested), "Upstream quota exceeded")

        named = {"name": "APIError", "data": {"message": "Model overloaded"}}
        self.assertEqual(server._format_opencode_error(named), "APIError: Model overloaded")

        wrapped = {"error": {"type": "unknown", "message": "Invalid session"}}
        self.assertEqual(server._format_opencode_error(wrapped), "Invalid session")

    def test_gen_opencode_cli_raises_readable_error(self):
        payload = json.dumps({
            "type": "error",
            "timestamp": 123,
            "sessionID": "ses_test",
            "error": {"name": "RateLimitError", "data": {"message": "Too many requests"}},
        })
        with mock.patch.object(server, "run_cli_async", mock.AsyncMock(return_value=payload)):
            with self.assertRaises(RuntimeError) as ctx:
                asyncio.run(server.gen_opencode_cli({"timeout": 30}, "opencode-go/test", "hi", "light", ""))
        self.assertIn("RateLimitError: Too many requests", str(ctx.exception))

    def test_add_note_respects_life_sim_board_name(self):
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute(
            "CREATE TABLE notes(id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT, text TEXT, ts REAL, expires REAL, status TEXT, down_by TEXT, down_at REAL, reason TEXT, seen INTEGER DEFAULT 0)"
        )
        conn.execute(
            "CREATE TABLE world_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, day TEXT, kind TEXT, actors TEXT, text TEXT)"
        )
        with mock.patch.object(world, "S", server), \
             mock.patch.object(server, "db", conn), \
             mock.patch.object(server, "AGENTS", {"claude": {"name": "Claude"}}), \
             mock.patch.object(world, "life_sim_enabled", return_value=False):
            world.add_note("claude", "欢迎新朋友")
            row = conn.execute("SELECT text FROM world_log ORDER BY id DESC LIMIT 1").fetchone()
            self.assertIn("公告板", row["text"])
            self.assertNotIn("冰箱门", row["text"])

        with mock.patch.object(world, "S", server), \
             mock.patch.object(server, "db", conn), \
             mock.patch.object(server, "AGENTS", {"claude": {"name": "Claude"}}), \
             mock.patch.object(world, "life_sim_enabled", return_value=True):
            world.add_note("claude", "牛奶快没了")
            row = conn.execute("SELECT text FROM world_log ORDER BY id DESC LIMIT 1").fetchone()
            self.assertIn("冰箱门", row["text"])
        conn.close()

    def test_filter_wikisource_hits(self):
        hits = [
            {"title": "某地人民法院民事判决书"},
            {"title": "某人刑事裁定書"},
            {"title": "書林清話"},
        ]
        filtered = habitat._filter_wikisource_hits(hits, "書林清話", "zh")
        self.assertEqual([h["title"] for h in filtered], ["書林清話"])

        legal = habitat._filter_wikisource_hits(hits, "民事判决书", "zh")
        self.assertEqual(len(legal), 3)

        only_noise = [{"title": "某地人民法院民事判决书"}]
        self.assertEqual(habitat._filter_wikisource_hits(only_noise, "测试", "zh"), only_noise)

    def test_gen_api_degrades_to_text_when_image_rejected(self):
        sent_bodies = []

        class FakeResp:
            def __init__(self, status_code, text="", json_data=None):
                self.status_code = status_code
                self.text = text
                self._json = json_data or {}

            def json(self):
                return self._json

        class FakeAsyncClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None):
                sent_bodies.append(dict(messages=[dict(m) for m in json["messages"]]))
                if len(sent_bodies) == 1:
                    return FakeResp(400, '{"error":{"message":"Invalid request parameters"}}')
                return FakeResp(200, json_data={
                    "choices": [{"message": {"content": "收到文字啦"}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                })

        with tempfile.TemporaryDirectory() as tmp:
            pic = Path(tmp) / "tiny.png"
            pic.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
            tok = server.CURRENT_IMAGE.set(pic)
            try:
                route = {"base_url": "https://example.invalid/v1", "key_env": "", "vision": True, "max_tokens": 128}
                with mock.patch.object(server.httpx, "AsyncClient", FakeAsyncClient):
                    out = asyncio.run(server.gen_api(route, "mimo-v2.6-flash", "看看这张图", "light", "chat"))
            finally:
                server.CURRENT_IMAGE.reset(tok)

        self.assertEqual(out, "收到文字啦")
        self.assertEqual(len(sent_bodies), 2)
        self.assertIsInstance(sent_bodies[0]["messages"][0]["content"], list)
        self.assertIsInstance(sent_bodies[1]["messages"][0]["content"], str)
        self.assertIn("暂不支持直接识图", sent_bodies[1]["messages"][0]["content"])
        self.assertNotIn("image_url", json.dumps(sent_bodies[1], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
