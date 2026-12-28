import importlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parent.parent


class TestPhaseBApi(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)
        for name in ("server.py", "world.py", "habitat.py"):
            shutil.copy2(REPO / name, self.root / name)
        shutil.copytree(REPO / "static", self.root / "static")
        (self.root / "personas").mkdir()
        (self.root / "personas" / "alpha.md").write_text("你是 Alpha。", encoding="utf-8")
        (self.root / ".env").write_text("DEEPSEEK_API_KEY=sk-top-secret-value\n", encoding="utf-8")
        cfg = {
            "host": "127.0.0.1",
            "port": 8765,
            "agents": [
                {
                    "id": "alpha",
                    "name": "Alpha",
                    "emoji": "A",
                    "color": "#336699",
                    "provider": "mock",
                    "light": "mock",
                    "strong": "mock",
                    "persona": "（完整人设在 personas/alpha.md）",
                }
            ],
            "world": {"enabled": False},
            "autonomy": {"enabled": False},
        }
        cfg_text = json.dumps(cfg, ensure_ascii=False)
        (self.root / "config.json").write_text(cfg_text, encoding="utf-8")
        (self.root / "config.example.json").write_text(cfg_text, encoding="utf-8")
        (self.root / "data").mkdir(exist_ok=True)
        (self.root / "data" / "config.json").write_text(cfg_text, encoding="utf-8")

        self.prev_cwd = os.getcwd()
        self.prev_data = os.environ.get("AIHOUSE_DATA_DIR")
        os.environ["AIHOUSE_DATA_DIR"] = str(self.root / "data")
        os.chdir(self.root)
        self.sys_path_added = str(self.root) not in sys.path
        if self.sys_path_added:
            sys.path.insert(0, str(self.root))
        for mod in ("server", "world", "habitat"):
            sys.modules.pop(mod, None)
        self.server = importlib.import_module("server")
        self.client = TestClient(self.server.app)

    def tearDown(self):
        self.client.close()
        try:
            self.server.db.close()
        except Exception:
            pass
        os.chdir(self.prev_cwd)
        if self.prev_data is None:
            os.environ.pop("AIHOUSE_DATA_DIR", None)
        else:
            os.environ["AIHOUSE_DATA_DIR"] = self.prev_data
        for mod in ("server", "world", "habitat"):
            sys.modules.pop(mod, None)
        if self.sys_path_added and str(self.root) in sys.path:
            sys.path.remove(str(self.root))
        self.tmp.cleanup()

    def _login(self):
        r = self.client.post("/api/setup", json={"username": "owner", "password": "password123"})
        self.assertEqual(r.status_code, 200)

    def test_workspace_and_commons_file_preview_security(self):
        r = self.client.get("/api/admin/resident/alpha/file", params={"path": "notes.md"})
        self.assertEqual(r.status_code, 401)
        self._login()

        ws = self.server.habitat.workspace_dir("alpha", self.server.DATA_DIR)
        (ws / "notes.md").write_text("# Hello\n你好世界", encoding="utf-8")
        (ws / "blob.bin").write_bytes(b"\x00\x01\x02binary")

        r = self.client.get("/api/admin/resident/alpha/file", params={"path": "notes.md"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertFalse(body["binary"])
        self.assertIn("你好世界", body["content"])

        r_bin = self.client.get("/api/admin/resident/alpha/file", params={"path": "blob.bin"})
        self.assertEqual(r_bin.status_code, 200)
        self.assertTrue(r_bin.json()["binary"])

        r_miss = self.client.get("/api/admin/resident/alpha/file", params={"path": "missing.md"})
        self.assertEqual(r_miss.status_code, 404)

        for bad in ("../state.json", "../../.env", "/etc/passwd", ".git/config"):
            rb = self.client.get("/api/admin/resident/alpha/file", params={"path": bad})
            self.assertEqual(rb.status_code, 400, f"expected 400 for {bad}, got {rb.status_code}")

        c_base = self.server.habitat.ensure_commons(self.server.DATA_DIR)
        (c_base / "board" / "welcome.md").write_text("欢迎来到公共板", encoding="utf-8")
        rc = self.client.get("/api/admin/commons/file", params={"sub": "board", "path": "welcome.md"})
        self.assertEqual(rc.status_code, 200)
        self.assertIn("欢迎来到公共板", rc.json()["content"])

        self.assertEqual(
            self.client.get("/api/admin/commons/file", params={"sub": "secrets", "path": "x"}).status_code,
            400,
        )
        self.assertEqual(
            self.client.get("/api/admin/commons/file", params={"sub": "board", "path": "../shared/a"}).status_code,
            400,
        )

    def test_backup_zip_includes_db_and_excludes_env(self):
        self.assertEqual(self.client.get("/api/admin/backup").status_code, 401)
        self._login()

        # Put a decoy .env inside data_dir to confirm recursive exclusion too.
        (self.server.DATA_DIR / ".env").write_text("SECRET=nope", encoding="utf-8")
        (self.server.DATA_DIR / "residents" / "alpha" / "memory").mkdir(parents=True, exist_ok=True)
        (self.server.DATA_DIR / "residents" / "alpha" / "memory" / "2026-12-25.md").write_text("日记内容", encoding="utf-8")

        r = self.client.get("/api/admin/backup")
        self.assertEqual(r.status_code, 200)
        self.assertIn("application/zip", r.headers.get("content-type", ""))

        with zipfile.ZipFile(io.BytesIO(r.content), "r") as zf:
            names = set(zf.namelist())
            self.assertIn("data/chat.db", names)
            self.assertIn("config.json", names)
            self.assertIn("personas/alpha.md", names)
            self.assertIn("data/residents/alpha/memory/2026-12-25.md", names)
            for n in names:
                base = Path(n).name.lower()
                self.assertFalse(base == ".env" or base.startswith(".env."), f"secret leaked: {n}")
            db_bytes = zf.read("data/chat.db")
            self.assertTrue(db_bytes.startswith(b"SQLite format 3\x00"))

    def test_modular_static_assets_served(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("no-store", r.headers.get("cache-control", "").lower())
        html = r.text
        m_css = re.search(r"/static/v/([0-9a-f]{10})/css/app\.css", html)
        m_js = re.search(r"/static/v/([0-9a-f]{10})/js/main\.js", html)
        self.assertIsNotNone(m_css, "missing versioned app.css URL")
        self.assertIsNotNone(m_js, "missing versioned main.js URL")
        ver = m_css.group(1)
        self.assertEqual(ver, m_js.group(1))

        for rel in ("css/app.css", "js/main.js", "js/console.js"):
            ra = self.client.get(f"/static/v/{ver}/{rel}")
            self.assertEqual(ra.status_code, 200, f"failed to serve versioned {rel}")
            self.assertIn("immutable", ra.headers.get("cache-control", "").lower())
            if rel == "js/console.js":
                self.assertIn("mfFb1", ra.text)
                self.assertIn("rfCooldown", ra.text)
        rh = self.client.head(f"/static/v/{ver}/js/console.js")
        self.assertEqual(rh.status_code, 200)
        self.assertIn("immutable", rh.headers.get("cache-control", "").lower())

        for asset in sorted((self.root / "static" / "css").glob("*.css")):
            ra = self.client.get(f"/static/css/{asset.name}")
            self.assertEqual(ra.status_code, 200, f"failed to serve {asset.name}")
            self.assertIn("no-cache", ra.headers.get("cache-control", "").lower())
        for asset in sorted((self.root / "static" / "js").glob("*.js")):
            ra = self.client.get(f"/static/js/{asset.name}")
            self.assertEqual(ra.status_code, 200, f"failed to serve {asset.name}")
            self.assertIn("no-cache", ra.headers.get("cache-control", "").lower())

        rt = self.client.get(f"/static/v/{ver}/..%2Fserver.py")
        self.assertEqual(rt.status_code, 404)


if __name__ == "__main__":
    unittest.main()
