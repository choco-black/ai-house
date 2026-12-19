"""Action tags the models write slightly off (2026-12-17): "[拍了拍 群主]" and tags tacked onto the end of a line."""
import unittest

from test_house_life import load


class ActionTags(unittest.TestCase):
    def setUp(self):
        self.s, temp = load()
        self.addCleanup(temp.cleanup)
        self.addCleanup(self.s.db.close)

    def test_pat_as_it_reads_in_the_log(self):
        self.assertEqual(self.s.parse_actions("[拍了拍 群主]"), ("", [("拍了拍", "群主", "")]))

    def test_tags_at_end_of_line(self):
        said, acts = self.s.parse_actions("群主，你鸡腿吃了没？[拍一拍 群主]")
        self.assertEqual(said, "群主，你鸡腿吃了没？")
        self.assertEqual(acts, [("拍一拍", "群主", "")])
        said, acts = self.s.parse_actions("好呀 [去 客厅] [吃 半锅 粥]")
        self.assertEqual((said, [a[0] for a in acts]), ("好呀", ["去", "吃"]))

    def test_other_brackets_stay_text(self):
        for t in ("早上好[sticker:Gemini早安]", "我说的[去]是去哪", "[sticker:GPT睡觉] 晚安"):
            self.assertEqual(self.s.parse_actions(t), (t, []))

    def test_log_shows_actions_as_actions(self):
        h = [{"tier": "system", "ts": 1797543600, "sender": "kimi", "text": "拍了拍 群主"}]
        self.assertIn("（Kimi 拍了拍 群主）", self.s.fmt_history(h))


if __name__ == "__main__":
    unittest.main()
