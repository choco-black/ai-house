"""Regression tests for the 10 P0/P1 reliability, privacy, concurrency, recovery, diary, and backup fixes."""
import asyncio
import base64
import hashlib
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent
FAKE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
FAKE_JPEG_B64 = base64.b64encode(FAKE_JPEG).decode("ascii")


def load_temp_server(tmp_dir: Path, extra_rw=None):
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copy2(REPO / f, tmp_dir / f)
    shutil.copytree(REPO / "static", tmp_dir / "static")
    (tmp_dir / "personas").mkdir(exist_ok=True)
    (tmp_dir / "personas" / "alpha.md").write_text("你是 Alpha。", encoding="utf-8")
    (tmp_dir / "personas" / "beta.md").write_text("你是 Beta。", encoding="utf-8")
    rw = {
        "enabled": True,
        "ssh_host": "instabox",
        "timeout": 45,
        "daily_limit": 12,
        "max_concurrent": 1,
        "frames": 6,
        "workshop_enabled": True,
        "workshop_root": "/data/workspace/ai-house",
        "workshop_daily_limit": 5,
        "workshop_max_steps": 4,
        "workshop_timeout": 90,
        "desktop_url": "",
    }
    if extra_rw:
        rw.update(extra_rw)
    cfg = {
        "host": "127.0.0.1",
        "port": 8765,
        "timezone": "Asia/Shanghai",
        "context_messages": 20,
        "max_bubbles": 4,
        "sticker_gap": 8,
        "world": {"enabled": True, "life_sim": False, "impulses": False},
        "autonomy": {"enabled": False},
        "remote_worker": rw,
        "agents": [
            {"id": "alpha", "name": "Alpha", "emoji": "A", "color": "#336699", "provider": "mock", "light": "mock", "strong": "mock", "vision": True},
            {"id": "beta", "name": "Beta", "emoji": "B", "color": "#669933", "provider": "mock", "light": "mock", "strong": "mock", "vision": False, "capabilities": ["text"]},
        ],
    }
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


class TestP0P1Fixes(unittest.TestCase):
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

    def test_speak_and_concurrent_workshop_no_deadlock(self):
        async def run():
            alpha_in_generate = asyncio.Event()
            release_speak = asyncio.Event()
            plan_done = json.dumps({
                "thought": "done",
                "writes": [{"path": "demo.txt", "content": "hi"}],
                "commands": [],
                "preview": "",
                "publish": [],
                "project_name": "demo",
                "done": True,
                "summary": "做好了",
            }, ensure_ascii=False)
            gen_calls = 0

            async def fake_generate(agent, prompt, tier, topic, web=False, turn=None):
                nonlocal gen_calls
                gen_calls += 1
                if gen_calls == 1:
                    alpha_in_generate.set()
                    await release_speak.wait()
                    return "[进工坊 做个小工具]"
                if "二档远程工坊任务" in prompt:
                    return plan_done
                return "做好啦"

            fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
            fake_exec = AsyncMock(return_value={
                "ok": True,
                "workspace": "/data/workspace/ai-house/alpha",
                "changed_files": ["demo.txt"],
                "command_results": [],
                "files": [{"path": "demo.txt", "size": 2}],
                "preview_path": "",
                "preview_b64": "",
                "desktop_opened": False,
                "synced_files": [],
            })

            with patch.object(self.srv, "generate", side_effect=fake_generate), \
                 patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
                 patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec):
                t_speak = asyncio.create_task(self.srv.speak(self.srv.AGENTS["alpha"], "group", "light", "做工具"))
                await alpha_in_generate.wait()
                # Start concurrent workshop task while speak() already holds Alpha's lock
                t_ws = asyncio.create_task(self.srv.run_workshop_task("alpha", "另一个任务", publish=False, trigger="admin", hold_lock=True))
                await asyncio.sleep(0.05)
                release_speak.set()
                reply, (ws_res, _img) = await asyncio.wait_for(asyncio.gather(t_speak, t_ws), timeout=5)
                return reply, ws_res

        reply, ws_res = asyncio.run(run())
        self.assertEqual(reply, "做好啦")
        self.assertTrue(ws_res["ok"])

    def test_workshop_publish_false_hard_blocks_commons_and_impulse_defaults_private(self):
        plan_trying_publish = json.dumps({
            "thought": "create private file",
            "writes": [{"path": "demo.txt", "content": "secret"}],
            "commands": [],
            "preview": "",
            "publish": ["demo.txt"],
            "project_name": "secret-proj",
            "done": True,
            "summary": "写好了私人文件。",
        }, ensure_ascii=False)
        captured_publish_args = []

        async def fake_exec(aid, payload, cfg):
            captured_publish_args.append(list(payload.get("publish") or []))
            return {
                "ok": True,
                "workspace": "/data/workspace/ai-house/alpha",
                "changed_files": ["demo.txt"],
                "command_results": [],
                "files": [{"path": "demo.txt", "size": 6}],
                "preview_path": "",
                "preview_b64": "",
                "desktop_opened": False,
                # Even if remote somehow returns synced_files, publish=False must ignore them
                "synced_files": [{"path": "demo.txt", "size": 6, "content_b64": base64.b64encode(b"secret").decode("ascii")}],
            }

        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", side_effect=fake_exec), \
             patch.object(self.srv, "generate", AsyncMock(return_value=plan_trying_publish)):
            res, _ = asyncio.run(self.srv.run_workshop_task("alpha", "写点私人草稿", publish=False, trigger="admin", hold_lock=True))

        self.assertTrue(res["ok"])
        self.assertEqual(res["published_files"], [])
        self.assertEqual(res["visibility"], "private")
        self.assertEqual(captured_publish_args, [[]])
        self.assertEqual(self.srv.habitat.list_commons_sub_files("projects", self.srv.DATA_DIR), [])

        # Autonomous impulse trigger must default to publish=False
        captured_call = {}

        async def spy_run_ws(aid, task, **kwargs):
            captured_call.update(kwargs)
            return {"ok": True, "status": "COMPLETED"}, None

        with patch.object(self.srv, "run_workshop_task", side_effect=spy_run_ws):
            asyncio.run(self.srv.lookup_workshop_for_resident("alpha", "随便折腾", trigger="impulse", hold_lock=True))
        self.assertFalse(captured_call["publish"])

    def test_workshop_private_task_never_leaks_to_other_resident_prompt(self):
        marker = "SECRET-TASK-XYZ-42"
        plan_done = json.dumps({
            "thought": "work privately",
            "writes": [{"path": "secret.txt", "content": "private"}],
            "commands": [],
            "preview": "",
            "publish": [],
            "project_name": "secret",
            "done": True,
            "summary": "完成",
        }, ensure_ascii=False)
        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        fake_exec = AsyncMock(return_value={
            "ok": True,
            "workspace": "/data/workspace/ai-house/alpha",
            "changed_files": ["secret.txt"],
            "command_results": [],
            "files": [{"path": "secret.txt", "size": 7}],
            "preview_path": "",
            "preview_b64": "",
            "desktop_opened": False,
            "synced_files": [],
        })
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec), \
             patch.object(self.srv, "generate", AsyncMock(return_value=plan_done)):
            res, _ = asyncio.run(self.srv.run_workshop_task("alpha", marker, publish=False, trigger="admin", hold_lock=True))
        self.assertTrue(res["ok"])
        beta_prompt = self.srv.build_prompt(self.srv.AGENTS["beta"], "group", [], "")
        self.assertNotIn(marker, beta_prompt)

    def test_removed_resident_private_files_archived_and_not_inherited(self):
        new_body = {
            "id": "momo",
            "new": True,
            "name": "Momo",
            "emoji": "🍑",
            "color": "#ff8899",
            "persona": "你是旧 Momo。",
            "provider": "mock",
            "welcome": False,
        }
        r_add = self.client.post("/api/admin/member", json=new_body)
        self.assertEqual(r_add.status_code, 200, r_add.text)
        ws = self.srv.habitat.workspace_dir("momo", self.srv.DATA_DIR)
        (ws / "diary_secret.txt").write_text("OLD-PRIVATE-FILE", encoding="utf-8")
        self.srv.habitat.sync_self_reflection("momo", "OLD-SELF", self.srv.DATA_DIR)
        mem = self.srv.habitat.resident_dir("momo", self.srv.DATA_DIR) / "memory"
        mem.mkdir(parents=True, exist_ok=True)
        (mem / "note.md").write_text("OLD-MEM", encoding="utf-8")
        self.srv.kv_set("feed:momo", json.dumps({"ts": 9999999999, "text": "OLD-FEED"}))

        r_rm = self.client.post("/api/admin/member/momo/remove", json={})
        self.assertEqual(r_rm.status_code, 200, r_rm.text)
        self.assertFalse(self.srv.habitat.resident_dir("momo", self.srv.DATA_DIR).exists())
        archived = list((self.srv.DATA_DIR / "removed").glob("momo-*/resident/workspace/diary_secret.txt"))
        self.assertTrue(archived)
        self.assertEqual(self.srv.kv_get("feed:momo"), "")

        # Re-add a brand new resident with the same id="momo"
        r_readd = self.client.post("/api/admin/member", json=dict(new_body, name="NewMomo", persona="你是新 Momo。"))
        self.assertEqual(r_readd.status_code, 200, r_readd.text)
        self.assertEqual(self.srv.habitat.list_workspace_files("momo", self.srv.DATA_DIR), [])
        self.assertEqual(self.srv.habitat.read_self_reflection("momo", self.srv.DATA_DIR), "")
        self.assertFalse((self.srv.habitat.resident_dir("momo", self.srv.DATA_DIR) / "memory" / "note.md").exists())

    def test_workshop_and_remote_daily_quota_concurrent_reservation(self):
        self.srv.CFG["remote_worker"]["workshop_daily_limit"] = 1
        self.srv.CFG["remote_worker"]["daily_limit"] = 1

        plan_done = json.dumps({
            "thought": "ok",
            "writes": [{"path": "a.txt", "content": "x"}],
            "commands": [],
            "preview": "",
            "publish": [],
            "project_name": "a",
            "done": True,
            "summary": "完成",
        }, ensure_ascii=False)

        async def slow_list(*a, **kw):
            await asyncio.sleep(0.05)
            return {"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []}

        fake_exec = AsyncMock(return_value={
            "ok": True,
            "workspace": "/data/workspace/ai-house/alpha",
            "changed_files": ["a.txt"],
            "command_results": [],
            "files": [{"path": "a.txt", "size": 1}],
            "preview_path": "",
            "preview_b64": "",
            "desktop_opened": False,
            "synced_files": [],
        })

        async def run_ws():
            with patch.object(self.srv.habitat, "list_remote_workshop", side_effect=slow_list), \
                 patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec), \
                 patch.object(self.srv, "generate", AsyncMock(return_value=plan_done)):
                return await asyncio.gather(
                    self.srv.run_workshop_task("alpha", "任务1", publish=False, trigger="admin", hold_lock=True),
                    self.srv.run_workshop_task("alpha", "任务2", publish=False, trigger="admin", hold_lock=True),
                    return_exceptions=True,
                )

        ws_results = asyncio.run(run_ws())
        ok_cnt = sum(1 for r in ws_results if isinstance(r, tuple) and r[0].get("ok"))
        err_cnt = sum(1 for r in ws_results if isinstance(r, RuntimeError) and "上限" in str(r))
        self.assertEqual(ok_cnt, 1)
        self.assertEqual(err_cnt, 1)

        async def slow_web(*a, **kw):
            await asyncio.sleep(0.05)
            return {"ok": True, "mode": "webpage", "title": "Example", "url": "https://example.com"}

        async def run_remote():
            with patch.object(self.srv.habitat, "fetch_remote_webpage", side_effect=slow_web):
                return await asyncio.gather(
                    self.srv.lookup_remote_for_resident("alpha", "webpage", "https://example.com"),
                    self.srv.lookup_remote_for_resident("alpha", "webpage", "https://example.org"),
                )

        rem_results = asyncio.run(run_remote())
        rem_ok = sum(1 for r, _ in rem_results if r.get("ok"))
        rem_err = sum(1 for r, _ in rem_results if not r.get("ok") and "上限" in str(r.get("error") or ""))
        self.assertEqual(rem_ok, 1)
        self.assertEqual(rem_err, 1)

    def test_workshop_partial_failure_not_marked_completed(self):
        plan_step1 = json.dumps({
            "thought": "step 1",
            "writes": [{"path": "demo.txt", "content": "half"}],
            "commands": [],
            "preview": "",
            "publish": [],
            "project_name": "half-app",
            "done": False,
            "summary": "",
        }, ensure_ascii=False)
        fake_list = AsyncMock(return_value={"ok": True, "workspace": "/data/workspace/ai-house/alpha", "files": []})
        fake_exec = AsyncMock(return_value={
            "ok": True,
            "workspace": "/data/workspace/ai-house/alpha",
            "changed_files": ["demo.txt"],
            "command_results": [],
            "files": [{"path": "demo.txt", "size": 4}],
            "preview_path": "",
            "preview_b64": "",
            "desktop_opened": False,
            "synced_files": [],
        })
        fake_gen = AsyncMock(side_effect=[plan_step1, RuntimeError("boom planner failed")])
        with patch.object(self.srv.habitat, "list_remote_workshop", fake_list), \
             patch.object(self.srv.habitat, "exec_remote_workshop", fake_exec), \
             patch.object(self.srv, "generate", fake_gen):
            res, _ = asyncio.run(self.srv.run_workshop_task("alpha", "做一半失败", publish=False, trigger="admin", hold_lock=True))

        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "PARTIAL")
        self.assertIn("boom", res["error"])
        self.assertEqual(res["changed_files"], ["demo.txt"])
        prompt_note = self.srv.habitat.format_workshop_for_prompt("做一半失败", res)
        self.assertIn("只做到一半", prompt_note)
        self.assertIn("demo.txt", prompt_note)

    def test_latest_workshop_result_no_false_match_and_scoped_files(self):
        h = self.srv.habitat
        day = self.srv.diary_day()
        h.save_workshop_project_files(
            "alpha", "proj-a",
            [{"path": "a.html", "size": 8, "content_b64": base64.b64encode(b"<h1>A</h1>").decode("ascii")}],
            self.srv.DATA_DIR,
        )
        h.save_workshop_project_files(
            "alpha", "proj-b",
            [{"path": "b.html", "size": 8, "content_b64": base64.b64encode(b"<h1>B</h1>").decode("ascii")}],
            self.srv.DATA_DIR,
        )
        sha_a = hashlib.sha256(FAKE_JPEG).hexdigest()
        self.srv.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        self.srv.image_path(sha_a).write_bytes(FAKE_JPEG)

        h.record_workshop_project("alpha", day, "做项目A", {
            "ok": True,
            "status": "COMPLETED",
            "project_name": "proj-a",
            "published_files": ["alpha/proj-a/a.html"],
            "image_sha": sha_a,
            "summary": "A完成",
        }, self.srv.DATA_DIR)
        h.record_workshop_project("alpha", day, "做项目B", {
            "ok": True,
            "status": "COMPLETED",
            "project_name": "proj-b",
            "published_files": ["alpha/proj-b/b.html"],
            "summary": "B完成",
        }, self.srv.DATA_DIR)
        # Push 30 unrelated discovery records
        for i in range(30):
            h.record_discovery_log("alpha", day, "book", f"book-{i}", {"ok": True, "sources": ["test"]}, self.srv.DATA_DIR)

        miss, miss_img = self.srv.latest_workshop_result("alpha", "NONEXISTENT")
        self.assertFalse(miss["ok"])
        self.assertIsNone(miss_img)

        hit, hit_img = self.srv.latest_workshop_result("alpha", "proj-a")
        self.assertTrue(hit["ok"])
        self.assertEqual(hit["published_files"], ["alpha/proj-a/a.html"])
        self.assertEqual(hit["image_sha"], sha_a)
        self.assertIsNotNone(hit_img)

    def test_write_diary_runs_on_activity_only_day_without_chat(self):
        day = self.srv.diary_day()
        self.srv.habitat.record_work_log(
            "alpha", day, "[远程工坊] 做个番茄钟", "完成了页面结构",
            self.srv.DATA_DIR, status="COMPLETED", changed_files=["index.html"],
        )
        self.srv.habitat.record_reading_log(
            "alpha", day, {"ok": True, "book": "lunyu.txt", "title": "論語", "pct": 25},
            self.srv.DATA_DIR,
        )
        seen_prompts = []

        async def fake_gen(agent, prompt, tier, topic):
            seen_prompts.append(prompt)
            return "今天没怎么和大家说话，不过自己在工坊折腾了番茄钟，还翻了四分之一的《論語》。感觉安静做点事也挺舒服的。\n心情：充实"

        with patch.object(self.srv, "generate", side_effect=fake_gen):
            asyncio.run(self.srv.write_diary("alpha", day))

        self.assertEqual(self.srv.kv_get(f"diary:alpha:{day}"), "done")
        self.assertEqual(len(seen_prompts), 1)
        self.assertIn("番茄钟", seen_prompts[0])
        self.assertIn("論語", seen_prompts[0])
        row = self.srv.db.execute("SELECT text FROM diary WHERE agent='alpha' AND day=?", (day,)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("番茄钟", row["text"])

    def test_stale_working_state_recovery_and_exception_cleanup(self):
        st = self.srv.habitat.load_state("alpha", self.srv.DATA_DIR)
        st["status"] = "WORKING"
        st["interruptible"] = False
        st["current_goal"] = "上次没做完"
        self.srv.habitat.save_state("alpha", st, self.srv.DATA_DIR)

        recovered = self.srv.habitat.recover_stale_work_states(self.srv.DATA_DIR, ["alpha", "beta"])
        self.assertEqual(recovered, ["alpha"])
        after = self.srv.habitat.load_state("alpha", self.srv.DATA_DIR)
        self.assertEqual(after["status"], "HOME")
        self.assertTrue(after["interruptible"])
        self.assertEqual(after["last_work_status"], "INTERRUPTED")
        self.assertEqual(after["current_goal"], "")

        # Simulate exception during emit_work_status("RUNNING", ...) inside run_workshop_task
        async def boom_emit(aid, status, *a, **kw):
            if status == "RUNNING":
                raise RuntimeError("ws push broken")

        with patch.object(self.srv, "emit_work_status", side_effect=boom_emit):
            with self.assertRaises(RuntimeError):
                asyncio.run(self.srv.run_workshop_task("alpha", "崩溃测试", publish=False, trigger="admin", hold_lock=True))
        after2 = self.srv.habitat.load_state("alpha", self.srv.DATA_DIR)
        self.assertEqual(after2["status"], "HOME")
        self.assertTrue(after2["interruptible"])

    def test_backup_zip_manifest_and_non_silent_skipped_files(self):
        self.srv.habitat.workspace_dir("alpha", self.srv.DATA_DIR)
        (self.srv.habitat.workspace_dir("alpha", self.srv.DATA_DIR) / "good.txt").write_text("ok", encoding="utf-8")
        (self.srv.habitat.workspace_dir("alpha", self.srv.DATA_DIR) / "bad.txt").write_text("fail", encoding="utf-8")

        orig_write = zipfile.ZipFile.write

        def flaky_write(self_zf, filename, arcname=None, *a, **kw):
            if str(filename).endswith("bad.txt"):
                raise OSError("permission denied")
            return orig_write(self_zf, filename, arcname=arcname, *a, **kw)

        with patch.object(zipfile.ZipFile, "write", flaky_write):
            r = self.client.get("/api/admin/backup")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("x-backup-skipped"), "1")
        with zipfile.ZipFile(io.BytesIO(r.content), "r") as zf:
            manifest = json.loads(zf.read("backup_manifest.json").decode("utf-8"))
        self.assertFalse(manifest["remote_workspace_included"])
        self.assertEqual(manifest["remote_workspace_root"], "/data/workspace/ai-house")
        self.assertEqual(len(manifest["skipped_files"]), 1)
        self.assertIn("bad.txt", manifest["skipped_files"][0]["path"])


if __name__ == "__main__":
    unittest.main()
