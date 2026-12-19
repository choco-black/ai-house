"""Optional route settings: Claude API prompt caching and web search, max_tokens_param, OpenRouter extras.
Nothing contacts a provider."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_house_life import load

CLAUDE_OK = {"content": [{"type": "text", "text": "好"}], "usage": {"input_tokens": 5, "output_tokens": 1,
                                                                    "cache_read_input_tokens": 100}}
API_OK = {"choices": [{"message": {"content": "好"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}


class FakeClient:
    def __init__(self, sent, reply):
        self.sent, self.reply = sent, reply

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, json=None):
        self.sent.append((url, json))
        return SimpleNamespace(status_code=200, text="", json=lambda: self.reply)


class RouteOptions(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp = load()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)

    async def call(self, fn, route, prompt, reply):
        sent = []
        with patch.object(self.s, "secret", return_value="test-only"), \
                patch.object(self.s.httpx, "AsyncClient", lambda **k: FakeClient(sent, reply)):
            await fn(route, "m", prompt, "light", "")
        return sent[0][1]

    async def test_claude_caches_the_head_and_searches_only_when_allowed(self):
        route = {"provider": "anthropic_api", "key_env": "K", "_web": True}
        body = await self.call(self.s.gen_anthropic_api, route, "人设和小屋【此刻】现在", CLAUDE_OK)
        self.assertEqual(body["messages"][0]["content"][0]["cache_control"], {"type": "ephemeral"})
        self.assertEqual(body["messages"][0]["content"][1]["text"], "【此刻】现在")
        self.assertNotIn("tools", body)
        self.assertFalse(self.s.can_web(route))
        route["web_search"] = True
        body = await self.call(self.s.gen_anthropic_api, route, "【此刻】现在", CLAUDE_OK)
        self.assertEqual(body["tools"][0]["name"], "web_search")
        self.assertTrue(self.s.can_web(route))

    async def test_api_extras(self):
        route = {"provider": "api", "base_url": "https://x.example/v1", "key_env": "K", "max_tokens_param": "max_completion_tokens",
                 "provider_prefs": {"order": ["a"]}, "extra_body": {"reasoning": {"enabled": False}}}
        body = await self.call(self.s.gen_api, route, "p", API_OK)
        self.assertIn("max_completion_tokens", body)
        self.assertNotIn("max_tokens", body)
        self.assertEqual(body["provider"], {"order": ["a"]})
        self.assertEqual(body["reasoning"], {"enabled": False})


if __name__ == "__main__":
    unittest.main()
