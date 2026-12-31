import asyncio
import json
import pathlib
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import server
import world


class TestNewResidentOnboarding(unittest.TestCase):
    def test_persona_of_prefers_data_dir_personas_over_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            data_dir = tmp_path / "data"
            root_dir = tmp_path / "root"
            (data_dir / "personas").mkdir(parents=True)
            (root_dir / "personas").mkdir(parents=True)
            (data_dir / "personas" / "minimax.md").write_text("DATA persona", encoding="utf-8")
            (root_dir / "personas" / "minimax.md").write_text("ROOT persona", encoding="utf-8")

            with patch.object(server, "DATA_DIR", data_dir), \
                 patch.object(server, "ROOT", root_dir), \
                 patch.dict(server.CFG, {"habitat": {"enabled": False}}, clear=False):
                self.assertEqual(server.persona_of({"id": "minimax", "persona": "stub"}), "DATA persona")

    def test_ensure_ai_group_appends_missing_agents(self):
        old_members = ["claude", "gpt"]
        row = server.db.execute("SELECT id, members FROM groups WHERE has_user=0 ORDER BY id LIMIT 1").fetchone()
        if not row:
            server.ensure_ai_group()
            row = server.db.execute("SELECT id, members FROM groups WHERE has_user=0 ORDER BY id LIMIT 1").fetchone()
        orig_json = row["members"]
        try:
            server.db.execute("UPDATE groups SET members=? WHERE id=?", (json.dumps(old_members), row["id"]))
            server.db.commit()
            with patch.dict(server.AGENTS, {"claude": {}, "gpt": {}, "minimax": {}}, clear=True):
                server.ensure_ai_group()
            updated = json.loads(
                server.db.execute("SELECT members FROM groups WHERE id=?", (row["id"],)).fetchone()["members"]
            )
            self.assertEqual(updated, ["claude", "gpt", "minimax"])
        finally:
            server.db.execute("UPDATE groups SET members=? WHERE id=?", (orig_json, row["id"]))
            server.db.commit()

    def test_maybe_welcome_real_space_skips_fridge_and_dinner_and_unready_hosts(self):
        fake_agents_list = [
            {"id": "newbie", "name": "Newbie", "welcome": True},
        ]
        fake_agents = {
            "newbie": {"id": "newbie", "name": "Newbie"},
            "ready_ai": {"id": "ready_ai", "name": "ReadyAI"},
            "dormant_ai": {"id": "dormant_ai", "name": "DormantAI"},
        }
        added_notes = []
        cook_mock = AsyncMock()
        start_talk_mock = AsyncMock()
        push_house_mock = AsyncMock()

        def fake_add_note(who, text):
            added_notes.append((who, text))

        def fake_can_talk(agent):
            return agent.get("id") != "dormant_ai"

        async def _run():
            with patch.object(world, "S", server), \
                 patch.dict(server.CFG, {"agents": fake_agents_list, "world": {"life_sim": False}}, clear=False), \
                 patch.dict(server.AGENTS, fake_agents, clear=True), \
                 patch.dict(server.ROOM_NAME, {"r_newbie": "Newbie的房间"}, clear=True), \
                 patch.object(server, "room_of", return_value="r_newbie"), \
                 patch.object(server, "roommates_of", return_value=[]), \
                 patch.object(server, "kv_get", return_value=""), \
                 patch.object(server, "kv_set"), \
                 patch.object(server, "asleep", return_value=False), \
                 patch.object(server, "can_talk", side_effect=fake_can_talk), \
                 patch.object(server, "push_house", push_house_mock), \
                 patch.object(server, "start_talk", start_talk_mock), \
                 patch.object(world, "at_home", return_value=["newbie", "ready_ai", "dormant_ai"]), \
                 patch.object(world, "add_note", side_effect=fake_add_note), \
                 patch.object(world, "log"), \
                 patch.object(world, "cook_now", cook_mock):
                await world.maybe_welcome()
                await asyncio.sleep(0)

        asyncio.run(_run())
        self.assertEqual(len(added_notes), 1)
        self.assertEqual(added_notes[0][0], "ready_ai")
        self.assertNotIn("冰箱", added_notes[0][1])
        self.assertIn("公告板", added_notes[0][1])
        cook_mock.assert_not_called()
        start_talk_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
