import json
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


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        import json
        import tempfile
        self.tmp = tempfile.mkdtemp()
        P.set_home(self.tmp)
        self.docs = os.path.join(self.tmp, "docs")
        os.makedirs(os.path.join(self.docs, "BuildPlanner"))
        link = "https://mobalytics.gg/poe-2/builds/t"
        a = {"name": "Lvl 1-23 - T", "ascendancy": "Duelist1", "link": link,
             "skills": [{"id": "Metadata/Items/Gems/SkillGemIntimidate", "level_interval": [6, 100]},
                        {"id": "Metadata/Items/Gems/SkillGemPlayerDefault1HSword"},
                        {"id": "Metadata/Items/Gems/SkillGemHeraldOfAsh", "level_interval": [10, 100]}]}
        b = {"name": "Lvl 23-46 - T", "ascendancy": "Duelist1", "link": link,
             "skills": [{"id": "Metadata/Items/Gems/SkillGemCyclone", "level_interval": [22, 100]}]}
        P.save_build(json.dumps(a), "Lvl 1-23 - T", self.docs)
        P.save_build(json.dumps(b), "Lvl 23-46 - T", self.docs)

    def test_next_stage_gems_in_soon(self):
        t = P.build_now(18, "Duelist", self.docs)
        self.assertIn("Cyclone", [g["name"] for g in t["soon"]])
        self.assertNotIn("Player Default1 HSword", [g["name"] for g in t["now"]])
        t22 = P.build_now(22, "Duelist", self.docs)
        self.assertIn("Cyclone", [g["name"] for g in t22["now"]])
        t30 = P.build_now(30, "Duelist", self.docs)          # етап 23-46: геми 1-го етапу не повертаються
        self.assertNotIn("Herald of Ash", [g["name"] for g in t30["now"]])

    def test_default_attack_supports_and_stage_upgrades(self):
        import json
        import shutil
        bp = os.path.join(self.docs, "BuildPlanner")
        shutil.rmtree(bp)                                      # лише білд «U», без «T» з setUp
        os.makedirs(bp)
        link = "https://mobalytics.gg/poe-2/builds/u"
        a = {"name": "Lvl 1-23 - U", "ascendancy": "Duelist1", "link": link,
             "skills": [{"id": "Metadata/Items/Gems/SkillGemChargedSlash",
                         "support_skills": [{"id": "Metadata/Items/Gems/SupportGemMartialTempo"}]},
                        {"id": "Metadata/Items/Gem/SkillGemPlayerDefault1HSword",
                         "support_skills": [{"id": "Metadata/Items/Gems/SupportGemConcentratedEffect"}]}]}
        b = {"name": "Lvl 23-46 - U", "ascendancy": "Duelist1", "link": link,
             "skills": [{"id": "Metadata/Items/Gems/SkillGemChargedSlash",
                         "support_skills": [{"id": "Metadata/Items/Gems/SupportGemMartialTempo"},
                                            {"id": "Metadata/Items/Gems/SupportGemPrimalArmament"}]}]}
        P.save_build(json.dumps(a), "Lvl 1-23 - U", self.docs)
        P.save_build(json.dumps(b), "Lvl 23-46 - U", self.docs)
        t = P.build_now(20, "Duelist", self.docs)
        now = {g["name"]: g["supports"] for g in t["now"]}
        self.assertIn("Sword Slash", now)                     # базова атака з сапортами — видно, назва як у грі
        self.assertEqual(now["Charged Slash"], ["Rapid Attacks I"])   # SupportGemMartialTempo → назва з гри
        up = [g for g in t["soon"] if g.get("upgrade")]
        self.assertEqual([(g["name"], g["from"], g["supports"]) for g in up], [("Charged Slash", 23, ["Elemental Armament I"])])

    def test_ascendancy_name_as_class(self):
        self.assertIsNotNone(P.build_now(18, "Master at Arms", self.docs))

    def test_last_char_memory(self):
        P.with_last_char({"char": "Olli", "cls": "Duelist", "level": 30})
        st = P.with_last_char({"char": None, "cls": None, "level": None})
        self.assertEqual((st["char"], st["level"], st.get("level_guess")), ("Olli", 30, True))

    def test_new_character_not_last_known(self):
        P.with_last_char({"char": "Olli", "cls": "Duelist", "level": 17})
        lines = ['2026/12/14 14:32:25 1 a [INFO Client 1] Async connecting to fra.login.pathofexile2.com:21267',
                 '2026/12/14 14:33:17 2 b [DEBUG Client 1] Generating level 1 area "G1_1" with seed 3772261977',
                 '2026/12/14 14:33:20 3 c [INFO Client 1] : You have entered The Riverbank.']
        st = P.with_last_char(P.parse_client(lines))
        self.assertEqual((st["char"], st["cls"], st["level"], st.get("new_char")), (None, None, 1, True))
        self.assertFalse(st.get("level_guess"))

    def test_other_character_in_low_zone(self):
        P.with_last_char({"char": "Olli", "cls": "Duelist", "level": 40})
        st = P.with_last_char({"char": None, "cls": None, "level": None, "area": "G1_3", "area_level": 8, "town": False})
        self.assertEqual((st["char"], st["level"], st.get("level_guess")), (None, 8, True))
        st = P.with_last_char({"char": None, "cls": None, "level": None, "area": "G1_3", "area_level": 8, "town": True})
        self.assertEqual((st["char"], st["level"]), ("Olli", 40))     # місто — не ознака іншого персонажа

    def test_endgame_map_keeps_known_level(self):
        # мапа 74 у персонажа 92 рівня — не «інший персонаж»: лишається 92 (останній відомий)
        P.with_last_char({"char": "Olli", "cls": "Witch", "level": 92})
        st = P.with_last_char({"char": None, "cls": None, "level": None, "area": "MapCrypt", "area_level": 74, "town": False})
        self.assertEqual((st["char"], st["level"], st.get("level_guess"), st.get("level_zone")), ("Olli", 92, True, None))

    def test_login_resets_new_char(self):
        lines = ['2026/12/14 14:33:17 2 b [DEBUG Client 1] Generating level 1 area "G1_1" with seed 1',
                 '2026/12/14 15:13:11 3 c [INFO Client 1] Async connecting to fra.login.pathofexile2.com:21267',
                 '2026/12/14 15:13:30 4 d [DEBUG Client 1] Generating level 30 area "G2_4" with seed 2']
        st = P.parse_client(lines)
        self.assertFalse(st["new_char"])
        self.assertEqual(st["area"], "G2_4")

    def test_new_ascendancy_builds_match(self):
        data = {"ascendancy": "Sorceress3", "skills": [{"id": "Metadata/Items/Gems/SkillGemFireball", "level_interval": [1, 100]}]}
        P.save_build(json.dumps(data), "Varashta", self.docs)
        self.assertTrue(P.class_ok("Sorceress3", "Disciple of Varashta"))
        self.assertFalse(P.class_ok("Witch1", "Disciple of Varashta"))
        self.assertTrue(P.class_ok("Witch1", "SomeNewClass"))           # невідомий клас — не відсіюємо
        self.assertEqual(P.ascendancy_name("Witch3b"), "Abyssal Lich")

    def test_import_keeps_own_build_same_name(self):
        d = P.builds_dir(self.docs)
        own = {"name": "Witch", "skills": []}
        with open(os.path.join(d, "Witch.build"), "w") as f:
            json.dump(own, f)
        P.save_build(json.dumps({"name": "Witch", "link": "https://maxroll.gg/x", "skills": [1]}), "Witch", self.docs,
                     overwrite=True)
        self.assertEqual(P.load_json(os.path.join(d, "Witch.build"), {}), own)        # власний не перезаписано
        self.assertTrue(os.path.isfile(os.path.join(d, "Witch (2).build")))

    def test_delete_build_goes_to_trash(self):
        d = P.builds_dir(self.docs)
        with open(os.path.join(d, "X.build"), "w") as f:
            f.write("{}")
        P.delete_build("X.build", self.docs)
        self.assertFalse(os.path.exists(os.path.join(d, "X.build")))
        trash = os.path.join(P.DATA, "trash", "builds")
        self.assertTrue(any(f.endswith("-X.build") for f in os.listdir(trash)))

    def test_unidentified_and_poison(self):
        it = IT.parse_item("Item Class: Waystones\nRarity: Rare\nX\nWaystone (Tier 15)\n--------\nItem Level: 80\n--------\nUnidentified\n")
        self.assertEqual(WS.evaluate(it, MELEE)["verdict"], "ok")
        p = IT.parse_item("Item Class: Waystones\nRarity: Magic\nWaystone (Tier 5)\n--------\nItem Level: 60\n--------\n"
                          "Monsters have 30% chance to Poison on Hit\n")
        self.assertTrue(any("отрута" in x and "Для твого білда" in x for x in WS.evaluate(p, CASTER)["lines"]))


if __name__ == "__main__":
    unittest.main()
