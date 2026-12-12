import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import items as IT  # noqa: E402
import poe2c as P  # noqa: E402
import waystones as WS  # noqa: E402

WAY = """Item Class: Waystones
Rarity: Rare
Desolate Route
Waystone (Tier 14)
--------
Revives Available: 2 (augmented)
Pack Size: +34% (augmented)
Waystone Drop Chance: +75% (augmented)
--------
Item Level: 80
--------
{ Prefix Modifier "Shocking" (Tier: 1) }
Area has patches of Shocked Ground — Unscalable Value
{ Prefix Modifier "Painful" (Tier: 1) }
28(26-30)% increased Monster Damage
{ Suffix Modifier "of Splitting" (Tier: 2) }
Monsters fire 2 additional Projectiles
{ Suffix Modifier "of Destruction" (Tier: 1) }
Monsters have 293(260-300)% increased Critical Hit Chance
+26(26-30)% to Monster Critical Damage Bonus
--------
Can be used in a Map Device, allowing you to enter a Map. Waystones can only be used once.
"""

MELEE = {"skills": [{"id": "Metadata/Items/Gems/SkillGemCyclone"}]}
CASTER = {"skills": [{"id": "Metadata/Items/Gems/SkillGemSpark"}]}


class Waystones(unittest.TestCase):
    def test_parse_props_and_mods(self):
        it = IT.parse_item(WAY)
        self.assertEqual(it["props"]["Revives Available"], "2")
        self.assertEqual(it["props"]["Pack Size"], "+34%")
        self.assertIn("28% increased Monster Damage", it["mods"])

    def test_deadly_and_build_specific(self):
        r = IT.evaluate(IT.parse_item(WAY), MELEE)
        self.assertEqual(r["kind"], "waystone")
        self.assertEqual(r["verdict"], "no")
        self.assertTrue(any("додаткові снаряди" in x for x in r["lines"]))
        self.assertTrue(any("шокова земля" in x and "Для твого білда" in x for x in r["lines"]))
        r2 = WS.evaluate(IT.parse_item(WAY), CASTER)
        self.assertTrue(any("Не страшно для білда: шокова земля" in x for x in r2["lines"]))

    def test_clean_waystone(self):
        it = IT.parse_item("Item Class: Waystones\nRarity: Normal\nWaystone (Tier 5)\n--------\nItem Level: 60\n")
        self.assertEqual(WS.evaluate(it, MELEE)["verdict"], "good")


class Campaign(unittest.TestCase):
    def test_zone_guide(self):
        g = P.zone_guide("Freythorn")
        self.assertEqual(g["act"], 1)
        self.assertIn("+30 Spirit", g["rewards"])
        self.assertIsNone(P.zone_guide("Unknown Zone"))
        self.assertIsNotNone(P.zone_guide("Utzaal (Past)"))


if __name__ == "__main__":
    unittest.main()
