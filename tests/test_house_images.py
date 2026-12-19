"""Pictures from the owner reach the resident's model; text-only residents switch to their
vision_routes for that turn only; text turns send exactly what they sent before. Nothing contacts a provider."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
OK = {"choices": [{"message": {"content": "这是我呀"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 3}}


class FakeClient:
    def __init__(self, sent, **kwargs):
        self.sent = sent

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, json=None):
        self.sent.append((url, json))
        return SimpleNamespace(status_code=200, text="", json=lambda: OK, raise_for_status=lambda: None)


class ImageTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        tmp = Path(temp.name)
        shutil.copyfile(ROOT / "server.py", tmp / "server.py")
        cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        for a in cfg["agents"]:  # two plain OpenAI-compatible residents: one sees pictures, one switches for them
            if a["id"] == "kimi":
                a.update(provider="api", base_url="https://vision.example/v1", key_env="K", light="v", strong="v",
                         vision=True, preferred_routes=[], fallbacks=[])
            if a["id"] == "deepseek":
                a.update(provider="api", base_url="https://text.example/v1", key_env="K", light="t", strong="t",
                         vision=False, preferred_routes=[], fallbacks=[],
                         vision_routes=[{"base_url": "https://vision.example/v1", "light": "v", "vision": True}])
        (tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        (tmp / "static").mkdir()
        spec = importlib.util.spec_from_file_location("aihouse_image_test_server", tmp / "server.py")
        cls.server = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: cls.server}), patch.dict("os.environ", {"AIHOUSE_CONFIG": "config.json"}):
            try:
                spec.loader.exec_module(cls.server)
            finally:
                if hasattr(cls.server, "db"):
                    cls.addClassCleanup(cls.server.db.close)
        s = cls.server
        s.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        cls.sha = "a" * 64
        s.image_path(cls.sha).write_bytes(b"\xff\xd8\xff\xe0fakejpeg")

    def setUp(self):
        self.server.ROUTE_COOLDOWN.clear()

    async def ask(self, who, pic):
        s, sent = self.server, []
        token = s.CURRENT_IMAGE.set(s.image_path(self.sha) if pic else None)
        try:
            with patch.object(s, "secret", return_value="test-only"), \
                 patch.object(s.httpx, "AsyncClient", lambda **k: FakeClient(sent, **k)), \
                 patch.object(s, "record_usage", lambda *a, **k: None):
                await s.generate(s.AGENTS[who], "p", "light", "")
        finally:
            s.CURRENT_IMAGE.reset(token)
        return sent

    def test_newest_owner_picture_in_last_lines(self):
        s = self.server
        hist = [{"sender": "user", "text": f"[图片:{self.sha}]\n猜猜这是谁？"}, {"sender": "kimi", "text": "嗯？"}]
        self.assertEqual(s.image_for_turn(hist), s.image_path(self.sha))
        self.assertIsNone(s.image_for_turn([{"sender": "user", "text": "没有图"}]))
        self.assertIsNone(s.image_for_turn(hist[:1] + [{"sender": "x", "text": "."}] * 6))

    def test_history_shows_words_not_hashes(self):
        text = self.server.fmt_history([{"sender": "user", "text": f"[图片:{self.sha}]\n猜猜", "ts": 1797285000, "tier": "light"}])
        self.assertIn("（发了一张图片）", text)
        self.assertNotIn(self.sha, text)

    async def test_vision_resident_gets_image_part(self):
        sent = await self.ask("kimi", True)
        content = sent[0][1]["messages"][0]["content"]
        self.assertEqual(content[1]["type"], "image_url")
        self.assertTrue(content[1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))

    async def test_text_turn_unchanged(self):
        sent = await self.ask("kimi", False)
        self.assertEqual(sent[0][1]["messages"][0]["content"], "p")

    async def test_text_only_resident_switches_for_the_picture_turn_only(self):
        sent = await self.ask("deepseek", True)
        self.assertIn("vision.example", sent[0][0])
        self.assertEqual(sent[0][1]["messages"][0]["content"][1]["type"], "image_url")
        sent = await self.ask("deepseek", False)
        self.assertNotIn("image_url", json.dumps(sent[0][1]))


if __name__ == "__main__":
    unittest.main()
