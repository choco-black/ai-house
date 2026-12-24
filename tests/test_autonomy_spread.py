"""Self-started chats: 12 a day, opened gradually between spread_hours. Offline."""
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load():
    temp = tempfile.TemporaryDirectory()
    tmp = Path(temp.name)
    for f in ("server.py", "world.py", "habitat.py"):
        shutil.copyfile(ROOT / f, tmp / f)
    shutil.copytree(ROOT / "personas", tmp / "personas")
    cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
    cfg["autonomy"].update(max_events_per_day=12, spread_hours=[7, 23])
    (tmp / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (tmp / "static").mkdir()
    spec = importlib.util.spec_from_file_location("aihouse_spread", tmp / "server.py")
    server = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(tmp))
    try:
        with patch.dict(sys.modules, {spec.name: server}), patch.dict("os.environ", {"AIHOUSE_CONFIG": "config.json"}):
            spec.loader.exec_module(server)
    finally:
        sys.path.remove(str(tmp))
    return server, temp


class Spread(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s, cls.temp = load()

    @classmethod
    def tearDownClass(cls):
        cls.s.db.close()
        cls.temp.cleanup()

    def at(self, h, m=0):
        return self.s.events_allowed_now(self.s.CFG["autonomy"], datetime(2026, 12, 7, h, m))

    def test_config(self):
        au = self.s.CFG["autonomy"]
        self.assertEqual(au["max_events_per_day"], 12)
        self.assertEqual(au["spread_hours"], [7, 23])

    def test_opens_gradually(self):
        self.assertEqual(self.at(3), 1)       # night: one is always allowed
        self.assertEqual(self.at(7), 1)
        self.assertEqual(self.at(12), 4)      # 5/16 of 12 -> 3.75 -> 4: a busy morning leaves 8 for later
        self.assertEqual(self.at(18), 9)
        self.assertEqual(self.at(23), 12)
        self.assertEqual(self.at(23, 59), 12)
        values = [self.at(h) for h in range(24)]
        self.assertEqual(values[7:], sorted(values[7:]))

    def test_without_spread_is_plain_cap(self):
        self.assertEqual(self.s.events_allowed_now({"max_events_per_day": 8}, datetime(2026, 12, 7, 9)), 8)


if __name__ == "__main__":
    unittest.main()
