import asyncio
import importlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent


def load_temp_server(tmp_dir: Path, extra_cfg=None):
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy2(REPO / f, tmp_dir / f)
    shutil.copytree(REPO / "static", tmp_dir / "static")
    (tmp_dir / "personas").mkdir(exist_ok=True)
    (tmp_dir / "personas" / "alpha.md").write_text("你是 Alpha。", encoding="utf-8")
    (tmp_dir / "personas" / "beta.md").write_text("你是 Beta。", encoding="utf-8")
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "timezone": "Asia/Shanghai",
        "context_messages": 20,
        "max_bubbles": 4,
        "sticker_gap": 8,
        "world": {"enabled": True, "life_sim": False, "impulses": False},
        "autonomy": {"enabled": False},
        "agents": [
            {"id": "alpha", "name": "Alpha", "emoji": "A", "color": "#336699", "provider": "mock", "light": "mock", "strong": "mock"},
            {"id": "beta", "name": "Beta", "emoji": "B", "color": "#669933", "provider": "mock", "light": "mock", "strong": "mock"},
        ],
    }
    if extra_cfg:
        cfg.update(extra_cfg)
    (tmp_dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (tmp_dir / ".env").write_text("", encoding="utf-8")
    old_cwd = os.getcwd()
    os.chdir(tmp_dir)
    for mod in ("server", "world", "habitat"):
        sys.modules.pop(mod, None)
    sys.path.insert(0, str(tmp_dir))
    try:
        srv = importlib.import_module("server")
    finally:
        os.chdir(old_cwd)
    return srv


class FakeResponse:
    def __init__(self, status_code=200, *, json_data=None, text="", content=b"", url=""):
        self.status_code = status_code
        self._json = json_data
        if content:
            self.content = content
            self.text = text or content.decode("utf-8", errors="replace")
        elif text:
            self.text = text
            self.content = text.encode("utf-8")
        elif json_data is not None:
            self.text = json.dumps(json_data, ensure_ascii=False)
            self.content = self.text.encode("utf-8")
        else:
            self.text = ""
            self.content = b""
        self.url = url

    def json(self):
        if self._json is not None:
            return self._json
        return json.loads(self.text or "{}")


class FakeClient:
    def __init__(self, handler):
        self._handler = handler

    async def get(self, url, params=None, headers=None, timeout=None, follow_redirects=True):
        return await self._handler("GET", str(url), params=params, json_body=None)

    async def post(self, url, params=None, headers=None, json=None, timeout=None):
        return await self._handler("POST", str(url), params=params, json_body=json)


class TestDiscoveryChannels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        self.srv = load_temp_server(self.root)
        self.auth_patch = patch.object(self.srv, "require_user", return_value="owner")
        self.viewer_patch = patch.object(self.srv, "require_viewer", return_value="owner")
        self.auth_patch.start()
        self.viewer_patch.start()
        self.client = TestClient(self.srv.app)

    def tearDown(self):
        self.client.close()
        self.auth_patch.stop()
        self.viewer_patch.stop()
        self.srv.db.close()
        for mod in ("server", "world", "habitat"):
            sys.modules.pop(mod, None)
        if str(self.root) in sys.path:
            sys.path.remove(str(self.root))
        self.tmp.cleanup()

    def test_provider_registry_extensibility(self):
        h = self.srv.habitat

        async def custom_fn(client, query, cfg):
            return [{"source": "CustomLib", "title": f"Custom {query}", "snippet": "extensible hit", "url": "https://example.com"}]

        h.register_discovery_provider("book", "custom_test", "测试源", custom_fn, priority=5)
        try:
            provs = h.list_discovery_providers()
            self.assertTrue(any(p["id"] == "custom_test" and p["enabled"] for p in provs["book"]))
            res = asyncio.run(
                h.run_discovery("book", "装订", {"categories": {"book": {"providers": ["custom_test"]}}}, client=FakeClient(lambda *a, **k: asyncio.sleep(0)))
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["items"][0]["source"], "CustomLib")
            self.assertEqual(res["items"][0]["title"], "Custom 装订")
        finally:
            h.unregister_discovery_provider("book", "custom_test")
        self.assertFalse(any(p["id"] == "custom_test" for p in h.list_discovery_providers()["book"]))

    def test_book_discovery_and_wikisource_shelve(self):
        h = self.srv.habitat
        long_text = "古籍装订有卷轴装、经折装、旋风装、蝴蝶装、包背装与线装诸式。" * 10

        async def handler(method, url, params=None, json_body=None):
            if "zh.wikisource.org" in url:
                if (params or {}).get("list") == "search":
                    return FakeResponse(json_data={"query": {"search": [{"title": "書林清話", "snippet": "<b>线装</b>与版本考"}]}})
                return FakeResponse(json_data={"query": {"pages": {"1": {"title": "書林清話", "fullurl": "https://zh.wikisource.org/wiki/書林清話", "extract": long_text}}}})
            if "api.bgm.tv" in url:
                return FakeResponse(json_data={"data": [{"id": 123, "name_cn": "中国古籍装订史", "platform": "书籍", "date": "2020-01-01", "rating": {"score": 8.4}, "summary": "介绍线装工艺"}]})
            if "openlibrary.org" in url:
                return FakeResponse(json_data={"docs": [{"title": "Bookbinding", "author_name": ["Jane Doe"], "first_publish_year": 1998, "subject": ["Craft"], "key": "/works/OL1W"}]})
            if "arxiv.org" in url:
                xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/abs/2501.0001</id><title>Historical Paper</title><published>2025-01-01T00:00:00Z</published><author><name>A. B</name></author><summary>Study of paper bindings.</summary></entry></feed>"""
                return FakeResponse(text=xml)
            return FakeResponse(404)

        fc = FakeClient(handler)
        res = asyncio.run(h.run_discovery("book", "装订", client=fc))
        self.assertTrue(res["ok"])
        self.assertIn("维基文库(zh)", res["sources"])
        self.assertIn("Bangumi书籍", res["sources"])
        self.assertIn("arXiv", res["sources"])
        prompt = h.format_discovery_for_prompt("book", res)
        self.assertIn("搬上架", prompt)
        self.assertIn("<untrusted_discovery_content", prompt)

        # Auto-shelve command
        s1 = asyncio.run(h.run_discovery("book", "搬上架 書林清話", {"shelve_daily_limit": 1}, data_dir=self.srv.DATA_DIR, aid="alpha", day="2026-12-28", client=fc))
        self.assertTrue(s1["ok"])
        self.assertEqual(s1["shelved"]["title"], "書林清話")
        books = h.list_library_books(self.srv.DATA_DIR)
        self.assertTrue(any(b["title"] == "書林清話" for b in books))

        # Daily shelve limit enforced
        s2 = asyncio.run(h.run_discovery("book", "搬上架 書林清話", {"shelve_daily_limit": 1}, data_dir=self.srv.DATA_DIR, aid="alpha", day="2026-12-28", client=fc))
        self.assertFalse(s2["ok"])
        self.assertIn("上限", s2["error"])

    def test_music_discovery_itunes_lrclib_and_musicbrainz(self):
        h = self.srv.habitat

        async def handler(method, url, params=None, json_body=None):
            if "itunes.apple.com" in url:
                return FakeResponse(json_data={"results": [{"trackName": "晴天", "artistName": "周杰伦", "collectionName": "叶惠美", "releaseDate": "2003-07-31T00:00:00Z", "primaryGenreName": "Pop", "trackTimeMillis": 269000, "previewUrl": "https://audio.example/p.m4a", "trackViewUrl": "https://music.apple.com/t"}]})
            if "lrclib.net" in url:
                return FakeResponse(json_data=[{"trackName": "晴天", "artistName": "周杰伦", "albumName": "叶惠美", "duration": 269, "plainLyrics": "故事的小黄花\n从出生那年就飘着"}])
            if "musicbrainz.org" in url:
                return FakeResponse(json_data={"recordings": [{"id": "mb-1", "title": "晴天", "artist-credit": [{"name": "周杰伦"}], "length": 269000, "releases": [{"title": "叶惠美", "date": "2003"}]}]})
            return FakeResponse(404)

        res = asyncio.run(h.run_discovery("music", "晴天", client=FakeClient(handler)))
        self.assertTrue(res["ok"])
        self.assertIn("iTunes", res["sources"])
        self.assertIn("LRCLIB歌词", res["sources"])
        self.assertTrue(any("故事的小黄花" in it["snippet"] for it in res["items"]))

    def test_news_discovery_filters_finance_and_includes_hn(self):
        h = self.srv.habitat

        async def handler(method, url, params=None, json_body=None):
            if "news.google.com" in url:
                xml = """<rss version="2.0"><channel>
                  <item><title>上证指数跌超2% 收盘播报</title><description>A股行情</description><link>https://news.example/stock</link></item>
                  <item><title>开源本地模型工具发布新版</title><description>支持更快推理</description><link>https://news.example/llm</link></item>
                </channel></rss>"""
                return FakeResponse(text=xml)
            if "hn.algolia.com" in url:
                return FakeResponse(json_data={"hits": [{"objectID": "99", "title": "Show HN: Small Wiki Reader", "points": 120, "num_comments": 35, "url": "https://hn.example/wiki"}]})
            return FakeResponse(404)

        res = asyncio.run(h.run_discovery("news", "AI 工具", client=FakeClient(handler)))
        self.assertTrue(res["ok"])
        titles = [it["title"] for it in res["items"]]
        self.assertFalse(any("上证" in t for t in titles))
        self.assertTrue(any("开源本地模型" in t for t in titles))
        self.assertTrue(any("Show HN" in t for t in titles))

    def test_media_discovery_bangumi_calendar_mangadex_steam(self):
        h = self.srv.habitat

        async def handler(method, url, params=None, json_body=None):
            if url.endswith("/calendar"):
                return FakeResponse(json_data=[{"weekday": {"id": 1, "cn": "星期一"}, "items": [{"name_cn": "示例新番", "name": "Sample", "rating": {"score": 8.1}, "url": "https://bgm.tv/subject/1"}]}])
            if "api.bgm.tv/v0/search" in url:
                return FakeResponse(json_data={"data": [{"id": 2, "name_cn": "葬送的芙莉莲", "platform": "漫画", "date": "2020-08-18", "rating": {"score": 8.6}, "summary": "魔王打倒后的旅途"}]})
            if "api.mangadex.org" in url:
                return FakeResponse(json_data={"data": [{"id": "m1", "attributes": {"title": {"en": "Frieren"}, "status": "ongoing", "year": 2020, "tags": [{"attributes": {"name": {"en": "Fantasy"}}}], "description": {"en": "Post-quest journey"}}}]})
            if "store.steampowered.com/api/storesearch" in url:
                return FakeResponse(json_data={"items": [{"id": 367520, "name": "空洞骑士", "price": {"final": 5800}}]})
            if "store.steampowered.com/api/appdetails" in url:
                return FakeResponse(json_data={"367520": {"data": {"short_description": "<p>探索昆虫王国。</p>"}}})
            if "zh.moegirl.org.cn" in url:
                return FakeResponse(json_data=["芙莉莲", ["芙莉莲"], [""], ["https://zh.moegirl.org.cn/芙莉莲"]])
            return FakeResponse(404)

        fc = FakeClient(handler)
        cal = asyncio.run(h.run_discovery("media", "今日新番", client=fc))
        self.assertTrue(cal["ok"])
        self.assertEqual(cal["items"][0]["title"], "示例新番")

        res = asyncio.run(h.run_discovery("media", "芙莉莲", client=fc))
        self.assertTrue(res["ok"])
        self.assertIn("Bangumi", res["sources"])
        self.assertIn("MangaDex", res["sources"])
        self.assertIn("Steam", res["sources"])
        self.assertIn("萌娘百科", res["sources"])

    def test_video_discovery_bilibili_youtube_and_extractor(self):
        h = self.srv.habitat
        pairs = h.extract_video_urls("看看 https://www.bilibili.com/video/BV1xx411c7mD 和 https://youtu.be/dQw4w9WgXcQ")
        self.assertIn(("bilibili", "BV1xx411c7mD"), pairs)
        self.assertIn(("youtube", "dQw4w9WgXcQ"), pairs)

        async def bili_handler(method, url, params=None, json_body=None):
            if "x/web-interface/view" in url:
                return FakeResponse(json_data={"code": 0, "data": {"bvid": "BV1xx411c7mD", "cid": 1176840, "title": "测试B站视频", "owner": {"name": "UP主"}, "tname": "科技", "duration": 185, "desc": "这是视频简介", "stat": {"view": 1000, "like": 100, "coin": 50}}})
            if "comment.bilibili.com" in url:
                return FakeResponse(text='<i><d>好耶</d><d>好耶</d><d>太强了</d><d>学到了</d></i>')
            return FakeResponse(404)

        b_res = asyncio.run(h.run_discovery("video", "BV1xx411c7mD", client=FakeClient(bili_handler)))
        self.assertTrue(b_res["ok"])
        self.assertEqual(b_res["items"][0]["source"], "B站视频")
        self.assertIn("好耶", b_res["items"][0]["snippet"])

        # YouTube with empty captions falls back cleanly to description
        async def yt_empty_cap(method, url, params=None, json_body=None):
            if "youtubei/v1/player" in url:
                return FakeResponse(json_data={"videoDetails": {"title": "Demo Video", "author": "Channel", "lengthSeconds": "90", "shortDescription": "Full video description here", "keywords": ["test"]}})
            if "youtube.com/watch" in url:
                return FakeResponse(text='"captionTracks":[{"baseUrl":"https://yt.example/cap","languageCode":"en"}]')
            if "yt.example/cap" in url:
                return FakeResponse(text="")
            return FakeResponse(404)

        y1 = asyncio.run(h.run_discovery("video", "https://www.youtube.com/watch?v=dQw4w9WgXcQ", client=FakeClient(yt_empty_cap)))
        self.assertTrue(y1["ok"])
        self.assertIn("Full video description here", y1["items"][0]["snippet"])
        self.assertIn("字幕暂不可用", y1["items"][0]["snippet"])

        # YouTube with non-empty XML captions
        async def yt_with_cap(method, url, params=None, json_body=None):
            if "youtubei/v1/player" in url:
                return FakeResponse(json_data={"videoDetails": {"title": "Cap Video", "author": "Channel", "lengthSeconds": "90", "shortDescription": "Desc"}})
            if "youtube.com/watch" in url:
                return FakeResponse(text='"captionTracks":[{"baseUrl":"https://yt.example/cap2","languageCode":"zh-Hans"}]')
            if "yt.example/cap2" in url:
                return FakeResponse(text='<transcript><text start="0">你好世界</text><text start="2">这是字幕</text></transcript>')
            return FakeResponse(404)

        y2 = asyncio.run(h.run_discovery("video", "dQw4w9WgXcQ", client=FakeClient(yt_with_cap)))
        self.assertTrue(y2["ok"])
        self.assertIn("你好世界 这是字幕", y2["items"][0]["snippet"])

    def test_server_actions_owner_video_and_admin_endpoints(self):
        # parse_actions covers all 5 new verbs
        for verb, arg in [("找书", "线装"), ("找歌", "晴天"), ("搜资讯", "AI"), ("查作品", "芙莉莲"), ("看视频", "BV1xx411c7mD")]:
            said, acts = self.srv.parse_actions(f"[{verb} {arg}]")
            self.assertEqual(said, "")
            self.assertEqual(acts[0][0], verb)
            self.assertEqual(acts[0][1], arg)

        # speak() follow-up invokes lookup_discovery_for_resident
        fake_disc = {"ok": True, "category": "music", "query": "晴天", "sources": ["iTunes"], "items": [{"source": "iTunes", "title": "晴天 — 周杰伦", "snippet": "专辑《叶惠美》"}]}
        with patch.object(self.srv, "generate", AsyncMock(side_effect=["[找歌 晴天]", "我刚查到周杰伦的《晴天》"])), \
             patch.object(self.srv, "lookup_discovery_for_resident", AsyncMock(return_value=fake_disc)) as m_lookup:
            text = asyncio.run(self.srv.speak(self.srv.AGENTS["alpha"], "group", "light", "晴天"))
            self.assertIn("晴天", text)
            m_lookup.assert_awaited_once()

        # Admin discover endpoint + resident discovery_history
        with patch.object(self.srv.habitat, "run_discovery", AsyncMock(return_value=fake_disc)):
            rd = self.client.get("/api/admin/discover?kind=music&q=%E6%99%B4%E5%A4%A9")
            self.assertEqual(rd.status_code, 200)
            self.assertTrue(rd.json()["ok"])

        rr = self.client.get("/api/admin/resident/alpha")
        self.assertEqual(rr.status_code, 200)
        self.assertIn("discovery_history", rr.json())

        # Settings view & save custom RSS feeds + discovery toggle
        rs = self.client.get("/api/admin/settings")
        self.assertEqual(rs.status_code, 200)
        self.assertIn("discovery_providers", rs.json())
        save = self.client.post("/api/admin/settings", json={
            "owner_intro": "",
            "timezone": "Asia/Shanghai",
            "autonomy": False,
            "world": True,
            "life_sim": False,
            "discovery_enabled": True,
            "news_custom_feeds": "tech|测试博客|https://example.com/rss.xml",
        })
        self.assertEqual(save.status_code, 200)
        self.assertEqual(len(save.json()["news_custom_feeds"]), 1)
        self.assertEqual(save.json()["news_custom_feeds"][0]["name"], "测试博客")

        # Owner video URL triggers auto context injection into run_round
        vid_res = {"ok": True, "category": "video", "query": "BV1xx411c7mD", "sources": ["B站视频"], "items": [{"source": "B站视频", "title": "测试视频", "subtitle": "UP主", "snippet": "简介：测试", "url": "https://www.bilibili.com/video/BV1xx411c7mD"}]}
        with patch.object(self.srv.habitat, "run_discovery", AsyncMock(return_value=vid_res)), \
             patch.object(self.srv, "start_group_round", AsyncMock()) as m_sgr:
            asyncio.run(self.srv._dispatch_owner_round("group", "大家看这个 https://www.bilibili.com/video/BV1xx411c7mD", self.srv.channel_info("group")))
            self.assertTrue(m_sgr.called)
            extra = m_sgr.call_args.kwargs.get("extra", "")
            self.assertIn("<untrusted_video_link", extra)
            self.assertIn("测试视频", extra)


if __name__ == "__main__":
    unittest.main()
