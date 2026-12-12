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
        self.assertEqual(IT.evaluate(IT.parse_item(other), BUILD, 20)["verdict"], "unknown")

    def test_no_build_and_unknown_slot(self):
        self.assertEqual(IT.evaluate(IT.parse_item(ARMOUR), None)["verdict"], "unknown")
        odd = ARMOUR.replace("Body Armours", "Relics")
        self.assertEqual(IT.evaluate(IT.parse_item(odd), BUILD)["verdict"], "unknown")


class Review(unittest.TestCase):
    B = {"name": "T", "skills": [{"id": "Metadata/Items/Gems/SkillGemCyclone",
                                  "support_skills": ["Metadata/Items/Gems/SupportGemIceBiteTwo"]}],
         "inventory_slots": [
             {"inventory_id": "Amulet1", "additional_text": "Azure Amulet\n1. +# to maximum Mana"},
             {"inventory_id": "Flask1", "additional_text": "Greater Life Flask"},
             {"inventory_id": "Flask1", "slot_x": 1, "additional_text": "Medium Mana Flask"},
             {"inventory_id": "Weapon1", "additional_text": "Glass Shank"},
             {"inventory_id": "Offhand2", "additional_text": "Aegis Buckler"},
             {"inventory_id": "BodyArmour1", "additional_text": "Full Plate\n1. +# to maximum Life"}]}

    def item(self, cls, name, base, mods=""):
        return IT.parse_item(f"Item Class: {cls}\nRarity: Rare\n{name}\n{base}\n--------\nItem Level: 40\n--------\n{mods}")

    def test_amulet_base_not_matched_by_word(self):
        r = IT.evaluate(self.item("Amulets", "X", "Gold Amulet"), self.B, 30)
        self.assertTrue(any("Гайд радить базу: Azure Amulet" in x for x in r["lines"]))

    def test_flask_picks_matching_entry(self):
        r = IT.evaluate(self.item("Life Flasks", "Greater Life Flask", "Greater Life Flask"), self.B, 30)
        self.assertTrue(any("База як у гайді (Greater Life Flask)" in x for x in r["lines"]))

    def test_buckler_matches_offhand(self):
        r = IT.evaluate(self.item("Bucklers", "X", "Aegis Buckler"), self.B, 30)
        self.assertTrue(any("База як у гайді (Aegis Buckler)" in x for x in r["lines"]))

    def test_rare_without_wanted_mods_is_not_no(self):
        r = IT.evaluate(self.item("Body Armours", "X", "Full Plate", "+40% to Fire Resistance\n"), self.B, 30)
        self.assertEqual(r["verdict"], "ok")

    def test_unidentified(self):
        it = IT.parse_item("Item Class: Body Armours\nRarity: Rare\nFull Plate\n--------\nItem Level: 40\n--------\nUnidentified\n")
        self.assertTrue(it.get("unidentified"))
        r = IT.evaluate(it, self.B, 30)
        self.assertTrue(any("Не ідентифіковано" in x for x in r["lines"]))

    def test_gems_roman_and_uncut(self):
        g = IT.parse_item("Item Class: Support Gems\nRarity: Gem\nIce Bite II\n--------\nLevel: 1\n")
        self.assertEqual(IT.evaluate(g, self.B, 30)["verdict"], "gem")
        u = IT.parse_item("Item Class: Uncut Skill Gems\nRarity: Currency\nUncut Skill Gem\n--------\nLevel: 5\n")
        self.assertEqual(IT.evaluate(u, self.B, 30)["verdict"], "unknown")

    def test_property_lines_not_mods(self):
        it = IT.parse_item("Item Class: Two Hand Swords\nRarity: Rare\nX\nGreatsword\n--------\nTwo Hand Sword\n"
                           "Physical Damage: 10-20\n--------\nItem Level: 40\n--------\n+20 to Strength\n")
        self.assertNotIn("Physical Damage: 10-20", it["mods"])


ADV = """Item Class: Body Armours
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
{ Rune Modifier — Elemental, Fire, Resistance }
+24(20-25)% to Fire Resistance (rune)
--------
{ Prefix Modifier "Rotund" (Tier: 7) — Life }
+87(80-99) to maximum Life
{ Suffix Modifier "of the Seal" (Tier: 4) — Elemental, Cold, Resistance }
+31(30-35)% to Cold Resistance
{ Prefix Modifier "Agile" (Tier: 5) — Defences }
15(14-20)% increased Evasion Rating
"""


class Advanced(unittest.TestCase):
    def test_advanced_same_mods_as_simple(self):
        a, b = IT.parse_item(ADV), IT.parse_item(ARMOUR)
        self.assertEqual(sorted(a["mods"]), sorted(b["mods"]))
        self.assertEqual(a["tiers"].get("+87 to maximum Life"), 7)

    def test_advanced_verdict(self):
        self.assertEqual(IT.evaluate(IT.parse_item(ADV), BUILD, 50)["verdict"], "good")


if __name__ == "__main__":
    unittest.main()
