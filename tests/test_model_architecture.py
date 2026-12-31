"""Phase A architecture tests: route pool, capabilities, health checks, system_models decoupling,
resident cognitive slots, conservative think_mode, and realtime activity/work_status events."""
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
FAKE_ROUTE_KEY = "sk-route-test-secret-WXYZ9876"


def load_isolated():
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
    spec = importlib.util.spec_from_file_location(f"model_arch_test_{id(temp)}", home / "server.py")
    server = importlib.util.module_from_spec(spec)
    env = {"AIHOUSE_CONFIG": "config.json", "AIHOUSE_DATA_DIR": str(home / "data")}
    with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", env), \
            patch.object(sys, "path", [str(home)] + sys.path):
        spec.loader.exec_module(server)
    return server, temp, home


class ModelArchitectureTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.s, temp, self.home = load_isolated()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)
        self.env = patch.dict("os.environ", {})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.owner = TestClient(self.s.app)
        self.owner.post("/api/setup", json={"username": "owner", "password": "12345678"})
        self.s.ensure_ai_group()
        self.s.refresh_house()

    def test_conservative_think_mode_and_settings(self):
        s = self.s
        self.assertEqual(s.think_mode(), "conservative")
        self.assertFalse(s.heuristic_judgment("为什么你今天这么早睡")[0])
        self.assertFalse(s.heuristic_judgment("这两个游戏比较一下哪个好玩")[0])
        self.assertTrue(s.heuristic_judgment("帮我调试这段 Python Traceback 报错")[0])
        self.assertTrue(s.heuristic_judgment("```python\nprint(1)\n```")[0])

        base_settings = self.owner.get("/api/admin/settings").json()
        self.assertEqual(base_settings["think_mode"], "conservative")
        self.assertEqual(self.owner.post("/api/admin/settings", json=dict(base_settings, think_mode="invalid")).status_code, 400)

        r = self.owner.post("/api/admin/settings", json=dict(base_settings, think_mode="manual"))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(s.heuristic_judgment("帮我调试这段 Python Traceback 报错")[0])

        r = self.owner.post("/api/admin/settings", json=dict(base_settings, think_mode="legacy"))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(s.heuristic_judgment("为什么")[0])

    def test_route_pool_crud_auth_secrets_and_delete_guard(self):
        guest = TestClient(self.s.app)
        self.assertEqual(guest.get("/api/admin/routes").status_code, 401)
        self.assertEqual(guest.post("/api/admin/route", json={}).status_code, 401)
        self.assertEqual(guest.post("/api/admin/system_models", json={}).status_code, 401)

        r = self.owner.post("/api/admin/route", json={
            "id": "ds_chat",
            "name": "DeepSeek Chat",
            "provider": "api",
            "base_url": "https://api.deepseek.com",
            "key_env": "TEST_DS_ROUTE_KEY",
            "api_key": FAKE_ROUTE_KEY,
            "model": "deepseek-chat",
            "capabilities": ["text"],
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(FAKE_ROUTE_KEY, r.text)
        cfg_text = (self.home / "config.json").read_text(encoding="utf-8")
        self.assertNotIn(FAKE_ROUTE_KEY, cfg_text)
        env_text = (self.home / "data" / ".env").read_text(encoding="utf-8")
        self.assertIn(f"TEST_DS_ROUTE_KEY={FAKE_ROUTE_KEY}", env_text)

        listed = self.owner.get("/api/admin/routes").json()
        self.assertNotIn(FAKE_ROUTE_KEY, json.dumps(listed))
        self.assertTrue(listed["routes"]["ds_chat"]["key_set"])
        self.assertEqual(listed["routes"]["ds_chat"]["key_tail"], FAKE_ROUTE_KEY[-4:])
        self.assertTrue(listed["routes"]["ds_chat"]["health"]["ready"])

        # Bind system_models.summarizer to ds_chat and test delete protection
        sr = self.owner.post("/api/admin/system_models", json={"summarizer": "ds_chat"})
        self.assertEqual(sr.status_code, 200, sr.text)
        self.assertEqual(self.owner.post("/api/admin/route/ds_chat/delete", json={}).status_code, 400)

        # Force delete clears reference cleanly
        dr = self.owner.post("/api/admin/route/ds_chat/delete", json={"force": True})
        self.assertEqual(dr.status_code, 200, dr.text)
        self.assertNotIn("ds_chat", self.s.CFG.get("routes", {}))
        self.assertNotIn("summarizer", self.s.CFG.get("system_models", {}))

    def test_cli_route_health_check_detects_missing_binary(self):
        with patch.object(self.s, "find", side_effect=RuntimeError("找不到命令 codex")):
            h = self.s.route_health({"provider": "codex_cli", "model": "gpt-6-luna"})
        self.assertFalse(h["ready"])
        self.assertIn("codex", h["reason"])

    def test_system_models_decoupled_from_residents_and_usage_separated(self):
        s = self.s
        self.owner.post("/api/admin/route", json={
            "id": "sys_sum",
            "name": "System Summarizer",
            "provider": "mock",
            "model": "tiny-sum",
        })
        self.owner.post("/api/admin/system_models", json={"summarizer": "sys_sum"})
        helper = s.helper_agent("summarizer")
        self.assertEqual(helper["id"], "_sys_summarizer")
        self.assertEqual(helper["provider"], "mock")
        self.assertEqual(helper["model"], "tiny-sum")

        s.record_usage(helper, {"provider": "mock", "_usage": {"tin": 100, "tout": 20}}, "tiny-sum", "p", "t")
        s.record_usage(s.AGENTS["claude"], {"provider": "mock", "_usage": {"tin": 50, "tout": 10}}, "mock", "p", "t")
        usage = self.owner.get("/api/admin/usage?days=1").json()
        res_agents = set(usage["days"][0]["agents"].keys())
        sys_agents = set(usage["system_days"][0]["agents"].keys())
        self.assertIn("claude", res_agents)
        self.assertNotIn("_sys_summarizer", res_agents)
        self.assertIn("_sys_summarizer", sys_agents)

    async def test_cognitive_slots_identity_safety_web_and_effort_helpers(self):
        s = self.s
        self.owner.post("/api/admin/route", json={
            "id": "r_chat",
            "name": "Wrong Name Should Not Leak",
            "provider": "api",
            "base_url": "https://example.invalid/v1",
            "key_env": "",
            "model": "fast-chat",
            "capabilities": ["text"],
        })
        self.owner.post("/api/admin/route", json={
            "id": "r_work",
            "name": "Work Route",
            "provider": "mock",
            "model": "work-model",
            "effort": "none",
            "capabilities": ["text", "web", "tools"],
        })
        self.owner.post("/api/admin/route", json={
            "id": "r_web",
            "name": "Web Route",
            "provider": "mock",
            "model": "web-model",
            "capabilities": ["text", "web"],
        })
        aid = "deepseek"
        orig_name = s.AGENTS[aid]["name"]
        s.AGENTS[aid]["slots"] = {"chat": "r_chat", "work": "r_work", "web": "r_web"}
        s.AGENTS[aid]["fallbacks"] = [{"provider": "api", "base_url": "https://bad.invalid/v1", "light": "bad-fb"}]
        s.CFG["agents"][2]["slots"] = dict(s.AGENTS[aid]["slots"])

        chat_a = s.resolve_slot_agent(s.AGENTS[aid], "chat")
        self.assertEqual(chat_a["id"], aid)
        self.assertEqual(chat_a["name"], orig_name)
        self.assertEqual(s.model_list(chat_a, "light"), ["fast-chat"])

        work_a = s.resolve_slot_agent(s.AGENTS[aid], "work")
        self.assertEqual(work_a["id"], aid)
        self.assertEqual(work_a["fallbacks"], [])
        self.assertEqual(s.model_list(work_a, "strong"), ["work-model"])
        self.assertEqual(s.gpt_effort(work_a, "strong"), "none")
        self.assertEqual(s.gpt_effort({"effort": {"light": "none", "strong": "low"}}, "strong"), "low")
        self.assertTrue(s.agent_can_web(s.AGENTS[aid]))

        # Editing member without sending slots preserves existing slots
        r = self.owner.post("/api/admin/member", json={
            "id": aid,
            "new": False,
            "name": orig_name,
            "emoji": "🐋",
            "color": "#3f66c8",
            "provider": "mock",
            "persona": "测试保留 slots。",
            "sleep": [3, 10],
            "habits": {"working": 2, "gaming": 2, "relaxing": 2, "exercising": 0.2},
        })
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(s.AGENTS[aid]["slots"]["work"], "r_work")

        # Testing work slot does not burn daily work quota
        before_calls = s.habitat.load_state(aid, s.DATA_DIR, s.AGENTS[aid])["work_calls_today"]
        t = self.owner.post(f"/api/admin/member/{aid}/test", json={"slot": "work"}).json()
        self.assertTrue(t["ok"], t)
        self.assertEqual(t["slot"], "work")
        after_calls = s.habitat.load_state(aid, s.DATA_DIR, s.AGENTS[aid])["work_calls_today"]
        self.assertEqual(before_calls, after_calls)

    async def test_activity_work_status_events_privacy_and_resident_logs(self):
        s = self.s
        self.assertFalse(s.guest_may_hear({"type": "activity", "agent": "claude", "kind": "wiki"}))
        self.assertFalse(s.guest_may_hear({"type": "work_status", "agent": "claude", "status": "RUNNING"}))

        events = []

        async def capture(payload):
            events.append(payload)

        with patch.object(s, "broadcast", capture):
            res = await s.run_work_task("claude", "整理工作区笔记")

        self.assertTrue(res["ok"], res)
        work_statuses = [e["status"] for e in events if e.get("type") == "work_status"]
        self.assertIn("QUEUED", work_statuses)
        self.assertIn("RUNNING", work_statuses)
        self.assertIn(res["status"], work_statuses)
        self.assertNotIn("claude", s.activities)

        s.habitat.sync_self_reflection("claude", "我最近学会了拆解问题。", s.DATA_DIR)
        info = self.owner.get("/api/admin/resident/claude").json()
        self.assertIn("我最近学会了拆解问题。", info["self_reflection"])
        self.assertTrue(len(info["work_logs"]) >= 1)
        self.assertEqual(info["work_logs"][0]["file"], f"work_{s.diary_day()}.md")

    def test_shared_route_model_overrides_and_lifecycle(self):
        s = self.s
        r = self.owner.post("/api/admin/route", json={
            "id": "shared_gw",
            "name": "Shared Gateway",
            "provider": "api",
            "base_url": "https://gateway.invalid/v1",
            "key_env": "",
            "model": "default-model",
            "light": "base-light",
            "strong": "base-strong",
            "session_header": "x-opencode-session",
            "capabilities": ["text", "reasoning"],
        })
        self.assertEqual(r.status_code, 200, r.text)

        # parse_route_ref / resolve_route_ref forms
        self.assertEqual(s.parse_route_ref("shared_gw"), ("shared_gw", {}))
        self.assertEqual(s.parse_route_ref("shared_gw@m-shorthand"), ("shared_gw", {"model": "m-shorthand"}))
        self.assertEqual(s.parse_route_ref({"route": "shared_gw", "model": "m-dict"}), ("shared_gw", {"model": "m-dict"}))
        ov_short = s.resolve_route_ref("shared_gw@m-shorthand")
        self.assertEqual(s.model_list(ov_short, "light"), ["m-shorthand"])
        self.assertEqual(s.model_list(ov_short, "strong"), ["m-shorthand"])
        ov_dict = s.resolve_route_ref({"route": "shared_gw", "model": "m-dict"})
        self.assertEqual(s.model_list(ov_dict, "light"), ["m-dict"])
        self.assertEqual(s.model_list(ov_dict, "strong"), ["m-dict"])
        self.assertEqual(ov_dict["_route_id"], "shared_gw")
        self.assertEqual(ov_dict["_model_override"], "m-dict")

        # Save two residents sharing shared_gw with different model overrides + one inline fallback
        inline_fb = {"provider": "mock", "model": "inline-fb"}
        s.CFG["agents"][0]["fallbacks"] = [inline_fb]
        s.AGENTS["claude"]["fallbacks"] = [inline_fb]

        for idx, (aid, chat_m, fb_m) in enumerate([
            ("claude", "claude-haiku-5-5", "claude-fb"),
            ("gpt", "gpt-6-luna", "gpt-fb"),
        ]):
            orig = s.AGENTS[aid]
            resp = self.owner.post("/api/admin/member", json={
                "id": aid,
                "new": False,
                "name": orig["name"],
                "emoji": orig.get("emoji", "🙂"),
                "color": orig.get("color", "#556677"),
                "provider": "mock",
                "persona": "测试共享线路覆盖模型。",
                "sleep": [0, 7],
                "habits": {"working": 2, "gaming": 1, "relaxing": 2, "exercising": 0.5},
                "slots": {"chat": {"route": "shared_gw", "model": chat_m}},
                "fallback_routes": [{"route": "shared_gw", "model": fb_m}],
            })
            self.assertEqual(resp.status_code, 200, resp.text)
            data = resp.json()["member"]
            self.assertEqual(data["slots"]["chat"], {"route": "shared_gw", "model": chat_m})
            self.assertEqual(data["fallback_routes"], [{"route": "shared_gw", "model": fb_m}])
            if idx == 0:
                # Inline fallback preserved, pool-ref dict NOT duplicated into extra.fallbacks
                raw_fbs = s.AGENTS[aid]["fallbacks"]
                self.assertEqual(len(raw_fbs), 2)
                self.assertEqual(raw_fbs[0], {"route": "shared_gw", "model": fb_m})
                self.assertEqual(raw_fbs[1], inline_fb)

        # Resolve slots & effective routes & distinct x-opencode-session headers
        tok = s.CURRENT_CHANNEL.set("group")
        try:
            c_chat = s.resolve_slot_agent(s.AGENTS["claude"], "chat")
            g_chat = s.resolve_slot_agent(s.AGENTS["gpt"], "chat")
            self.assertEqual(s.model_list(c_chat, "light"), ["claude-haiku-5-5"])
            self.assertEqual(s.model_list(g_chat, "light"), ["gpt-6-luna"])
            c_hdr = s.build_extra_headers(c_chat)["x-opencode-session"]
            g_hdr = s.build_extra_headers(g_chat)["x-opencode-session"]
            self.assertNotEqual(c_hdr, g_hdr)
            self.assertTrue(c_hdr.endswith("-claude"))
            self.assertTrue(g_hdr.endswith("-gpt"))
        finally:
            s.CURRENT_CHANNEL.reset(tok)

        c_eff = s.effective_slot_routes(s.AGENTS["claude"], "chat")
        self.assertEqual(s.model_list(c_eff[1], "light"), ["claude-fb"])

        # Cooldown clear handles dict pool-refs
        s.set_route_cooldown({"_route_id": "shared_gw"}, 600, "rate limit")
        self.assertIn("route:shared_gw", s.ROUTE_COOLDOWN)
        s.clear_route_cooldown(agent_id="claude")
        self.assertNotIn("route:shared_gw", s.ROUTE_COOLDOWN)

        # Delete guard catches dict pool-refs; force=true removes them and preserves inline fallback
        dr_block = self.owner.post("/api/admin/route/shared_gw/delete", json={})
        self.assertEqual(dr_block.status_code, 400)
        self.assertIn("claude.chat", dr_block.text)
        self.assertIn("claude.fallbacks", dr_block.text)
        dr_force = self.owner.post("/api/admin/route/shared_gw/delete", json={"force": True})
        self.assertEqual(dr_force.status_code, 200, dr_force.text)
        self.assertNotIn("chat", s.AGENTS["claude"].get("slots") or {})
        self.assertEqual(s.AGENTS["claude"].get("fallbacks"), [inline_fb])
        self.assertNotIn("fallbacks", s.AGENTS["gpt"])


if __name__ == "__main__":
    unittest.main()
