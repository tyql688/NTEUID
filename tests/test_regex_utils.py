import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace


def load_regex_utils():
    path = Path(__file__).resolve().parents[1] / "NTEUID" / "utils" / "regex_utils.py"
    spec = importlib.util.spec_from_file_location("nte_regex_utils", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestRegexDictFallback(unittest.TestCase):
    def test_recovers_named_groups_from_sayucore_event_when_regex_dict_empty(self):
        regex_utils = load_regex_utils()
        pattern = r"^(?P<char_name>[\u4e00-\u9fa5a-zA-Z0-9\-—·()（）]{1,20}?)(?P<scope>bot)?(?P<best>最强)?(面板|信息|详情|面包|🍞)$"
        ev = SimpleNamespace(
            raw_text="nte残虹bot最强面板",
            text="|nte残虹|bot|最强|面板|",
            regex_group=(),
            regex_dict={},
        )
        groups = regex_utils.get_regex_dict(ev, pattern)
        self.assertEqual(groups["char_name"], "残虹")
        self.assertEqual(groups["scope"], "bot")
        self.assertEqual(groups["best"], "最强")

    def test_prefers_existing_regex_dict_when_populated(self):
        regex_utils = load_regex_utils()
        ev = SimpleNamespace(
            raw_text="nte残虹面板",
            text="残虹面板",
            regex_dict={"char_name": "残虹", "scope": None, "best": None},
        )
        groups = regex_utils.get_regex_dict(ev, r"^unused$")
        self.assertEqual(groups["char_name"], "残虹")

    def test_recovers_with_yh_prefix(self):
        regex_utils = load_regex_utils()
        pattern = r"^(?P<char_name>[\u4e00-\u9fa5a-zA-Z0-9]+)(配队推荐|配队)$"
        ev = SimpleNamespace(raw_text="YH薄荷配队", text="", regex_dict={})
        groups = regex_utils.get_regex_dict(ev, pattern)
        self.assertEqual(groups["char_name"], "薄荷")


if __name__ == "__main__":
    unittest.main()
