import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import items as IT  # noqa: E402

ARMOUR = """Item Class: Body Armours
Rarity: Rare
Doom Shell
Advanced Rogue Garb
--------
Evasion Rating: 412 (augmented)
--------
Requires: Level 45, 68 Dex
--------
Item Level: 52
--------
+24% to Fire Resistance (rune)
--------
+87 to maximum Life
+31% to Cold Resistance
15% increased Evasion Rating
"""

UNIQUE = """Item Class: Helmets
Rarity: Unique
Blood Price
Iron Crown
--------
Requires: Level 12
--------
Item Level: 30
--------
+40 to maximum Life
--------
Corrupted
"""

GEM = """Item Class: Skill Gems
Rarity: Gem
Earthquake
--------
Level: 5
--------
Requires: Level 10
"""

BUILD = {
    "name": "Lvl 23-46 - Titan",
    "skills": [{"id": "Metadata/Items/Gems/SkillGemEarthquake", "level_interval": [3, 60],
                "support_skills": ["Metadata/Items/Gems/SupportGemFastForward"]}],
    "inventory_slots": [
        {"inventory_id": "BodyArmour1", "level_interval": [1, 100],
         "additional_text": "Advanced Rogue Garb\n1. +# to maximum Life\n2. Cold Resistance\n3. Lightning Resistance"},
        {"inventory_id": "Helm1", "unique_name": "Blood Price", "level_interval": [1, 100]},
    ],
}


class Items(unittest.TestCase):
    def test_parse(self):
        it = IT.parse_item(ARMOUR)
        self.assertEqual((it["cls"], it["rarity"], it["name"], it["base"], it["ilvl"], it["req"]),
                         ("Body Armours", "Rare", "Doom Shell", "Advanced Rogue Garb", 52, 45))
        self.assertIn("+24% to Fire Resistance", it["mods"])        # мітка (rune) прибрана
        self.assertIn("+87 to maximum Life", it["mods"])
        self.assertFalse(any("Evasion Rating: 412" in m for m in it["mods"]))

    def test_armour_matches_build(self):
        r = IT.evaluate(IT.parse_item(ARMOUR), BUILD, 50)
        self.assertEqual(r["verdict"], "good")
        self.assertTrue(any("База як у гайді" in x for x in r["lines"]))
        self.assertTrue(any("2 з 3" in x for x in r["lines"]))

    def test_level_requirement(self):
        r = IT.evaluate(IT.parse_item(ARMOUR), BUILD, 30)
        self.assertTrue(any("з 45 рівня" in x for x in r["lines"]))

    def test_recommended_unique(self):
        r = IT.evaluate(IT.parse_item(UNIQUE), BUILD, 20)
        self.assertEqual(r["verdict"], "good")
        self.assertTrue(any("Corrupted" in x for x in r["lines"]))

    def test_gem(self):
        r = IT.evaluate(IT.parse_item(GEM), BUILD, 20)
        self.assertEqual(r["verdict"], "gem")
        other = GEM.replace("Earthquake", "Spark")
        self.assertEqual(IT.evaluate(IT.parse_item(other), BUILD, 20)["verdict"], "no")

    def test_no_build_and_unknown_slot(self):
        self.assertEqual(IT.evaluate(IT.parse_item(ARMOUR), None)["verdict"], "unknown")
        odd = ARMOUR.replace("Body Armours", "Relics")
        self.assertEqual(IT.evaluate(IT.parse_item(odd), BUILD)["verdict"], "unknown")


if __name__ == "__main__":
    unittest.main()
