import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import poe2c as P  # noqa: E402

LINK = "https://maxroll.gg/poe2/planner/pufby0g9"


def b(name, lo, link=LINK):
    return {"name": name, "file": name + ".build", "link": link, "lo": lo, "hi": None, "asc": "Witch1"}


class MaxrollStages(unittest.TestCase):
    def test_group_titles_labels_ranges(self):
        t = "Minion Army Infernalist Leveling and End"
        out = P._group_stages([b(t + " - Mid", 80), b(t + " - Campaign", 1), b(t + " - Late", 92), b(t + " - Early Mapping", 60)])
        got = sorted((x["lo"], x["hi"], x["stage"], x["gtitle"]) for x in out)
        self.assertEqual(got, [(1, 59, "Campaign", t), (60, 79, "Early Mapping", t), (80, 91, "Mid", t), (92, 100, "Late", t)])

    def test_stage_range_from_skills(self):
        data = {"skills": [{"id": "x", "level_interval": [60, 100]}, {"id": "y", "level_interval": [62, 100]}, {"id": "z"}]}
        self.assertEqual(P._stage_range("Guide - Early Mapping", data), (60, None))
        self.assertEqual(P._stage_range("Lvl 23-46 - Guide", {}), (23, 45))

    def test_mobalytics_endgame_split(self):
        L = "https://mobalytics.gg/x"
        out = P._group_stages([dict(b("Lvl 46-65 - T", 46, L), hi=64), b("Early Endgame - T", 65, L), b("Endgame - T", 65, L)])
        rng = {x["stage"]: (x["lo"], x["hi"]) for x in out}
        self.assertEqual(rng, {"Lvl 46-65": (46, 64), "Early Endgame": (65, 84), "Endgame": (85, 100)})

    def test_gem_template_stripped(self):
        self.assertNotIn("{0}", P.gem_name("Metadata/Items/Gems/SkillGemSummonSpectre"))


if __name__ == "__main__":
    unittest.main()
