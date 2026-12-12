"""PoB-порівняння: чисті функції (нормалізація OCR, synth, вердикт, підсумок) і інтеграція з luajit, якщо він є."""
import asyncio
import os
import shutil
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))
import i18n  # noqa: E402
import pob  # noqa: E402

NEW = """Rarity: Magic
THORNY HERMIT GARB OF THE SEAL
--------
BODY ARMOUR: ITEM LEVEL 3
EVASION RATING: 16
ENERGY SHIELD: 16
--------
2(1-2) TO 4(3-4) PHYSICAL THORNS DAMAGE
+9(6-10)% TO COLD RESISTANCE"""

OLD = """Rarity: Normal
CHAIN MAIL
--------
BoDY ARMOUR: ITEM LEVEL 1
ARMOUR: 25
Evasion RATING: 16"""


def res(dps=0.0, ehp=0.0, ms=0.0, **kw):
    r = {"slot": "Body Armour", "delta": {"CombinedDPS%": dps, "TotalEHP%": ehp, "MovementSpeed": ms,
                                          "Life": kw.pop("life", 0), "EnergyShield": kw.pop("es", 0)},
         "base": {"SpiritUnreserved": 10}, "new": {"SpiritUnreserved": 10}, "capsLost": [], "reqMissing": []}
    r.update(kw)
    return r


class Normalize(unittest.TestCase):
    def test_example_magic(self):
        n = pob.normalize_item(NEW)
        self.assertEqual(n["rarity"], "Magic")
        self.assertEqual(n["names"], ["THORNY HERMIT GARB OF THE SEAL"])
        self.assertEqual(n["cls"], "BODY ARMOUR")
        self.assertEqual(n["ilvl"], 3)
        self.assertEqual(n["mods"], ["2(1-2) to 4(3-4) physical thorns damage", "+9(6-10)% to cold resistance"])
        self.assertEqual(n["implicits"], [])
        self.assertEqual(n["props"]["evasion rating"], "16")

    def test_example_normal_mixed_case(self):
        n = pob.normalize_item(OLD)
        self.assertEqual((n["rarity"], n["names"], n["cls"], n["ilvl"]), ("Normal", ["CHAIN MAIL"], "BoDY ARMOUR", 1))
        self.assertEqual(n["mods"], [])
        self.assertEqual(n["props"], {"armour": "25", "evasion rating": "16"})

    def test_rare_two_line_header_and_implicit_section(self):
        n = pob.normalize_item("Rarity: Rare\nDOOM LOOP\nRUBY RING\n--------\nRing: Item Level 40\n--------\n"
                               "+25(20-30)% TO FIRE RESISTANCE\n--------\n+40 TO MAXIMUM LIFE")
        self.assertEqual(n["names"], ["DOOM LOOP", "RUBY RING"])
        self.assertEqual(n["implicits"], ["+25(20-30)% to fire resistance"])
        self.assertEqual(n["mods"], ["+40 to maximum life"])

    def test_tier_labels_and_ocr_brackets(self):
        cm = pob.clean_mod
        self.assertEqual(cm("17 +9(6-10)% TO FIRE RESISTANCE"), "+9(6-10)% to fire resistance")
        self.assertEqual(cm("T7 +9% TO FIRE RESISTANCE"), "+9% to fire resistance")
        self.assertEqual(cm("PREFIX +12 TO MAXIMUM LIFE"), "+12 to maximum life")
        self.assertEqual(cm("SUFFIX S2 +5% TO CHAOS RESISTANCE"), "+5% to chaos resistance")
        self.assertEqual(cm("ADDS 2(1-2} TO COLD DAMAGE"), "adds 2(1-2) to cold damage")
        self.assertEqual(cm("+1O% INCREASED ATTACK SPEED"), "+10% increased attack speed")
        self.assertEqual(cm("9 (6 – 10)% TO COLD RESISTANCE"), "9(6-10)% to cold resistance")
        # число без «+» на початку, після якого слово, — це мод, а не тир
        self.assertEqual(cm("1 ADDED PASSIVE SKILL IS A JEWEL SOCKET"), "1 added passive skill is a jewel socket")

    def test_weapon_classes_and_requirements(self):
        for line, cls in (("Bow: ITEM LEVEL 3", "Bow"), ("ONE HAND SWORD: ITEM LEVEL 1", "ONE HAND SWORD"),
                          ("TALISMAN: ITEM LEVEL 3", "TALISMAN")):
            n = pob.normalize_item(f"Rarity: Magic\nX\n--------\n{line}\nREQUIRES: LEVEL 10, 20 STR\n--------\n+1 TO STRENGTH")
            self.assertEqual(n["cls"], cls)
            self.assertEqual(n["req"], {"level": 10, "str": 20})
            self.assertEqual(n["mods"], ["+1 to strength"])

    def test_item_class_line_and_flags(self):
        n = pob.normalize_item("Item Class: Rings\nRarity: Rare\nA\nB\n--------\nQuality: +20% (augmented)\n"
                               "--------\n+5 to strength\nCorrupted")
        self.assertEqual((n["cls"], n["quality"], n["corrupted"]), ("Rings", 20, True))
        self.assertEqual(n["mods"], ["+5 to strength"])

    def test_missing_rarity(self):
        self.assertEqual(pob.normalize_item("A\nB\n----\n+5 to strength")["rarity"], "Rare")
        self.assertEqual(pob.normalize_item("CHAIN MAIL\n----\nARMOUR: 25")["rarity"], "Magic")


class Synth(unittest.TestCase):
    BUILD = {"ascendancy": "Duelist1", "passives": [{"id": "a"}, {"id": "b", "level_interval": [30, 100]}],
             "skills": [{"id": "Metadata/Items/Gem/SkillGemPlayerDefault1HSword"},
                        {"id": "Metadata/Items/Gems/SkillGemX", "level_interval": [1, 100],
                         "support_skills": [{"id": "Metadata/Items/Gems/SupportGemY"}]},
                        {"id": "Metadata/Items/Gems/SkillGemZ", "level_interval": [40, 100]}]}

    def test_payload_by_level(self):
        p = pob.synth_payload(self.BUILD, 20)
        self.assertEqual((p["class"], p["ascendancy"], p["level"]), ("Duelist", "Duelist1", 20))
        self.assertEqual(p["passives"], ["a"])
        self.assertEqual(p["skills"], [{"id": "Metadata/Items/Gems/SkillGemX", "supports": ["Metadata/Items/Gems/SupportGemY"]}])
        self.assertIsNone(p["mainSkill"])
        p = pob.synth_payload(self.BUILD, 45, main_skill="Z")
        self.assertEqual(p["passives"], ["a", "b"])
        self.assertEqual(len(p["skills"]), 2)
        self.assertEqual(p["mainSkill"], "Z")

    def test_class_fallback(self):
        self.assertEqual(pob.synth_payload({"passives": []}, 5, "witch")["class"], "Witch")


class Verdict(unittest.TestCase):
    def test_better(self):
        self.assertEqual(pob.verdict(res(dps=4.8)), "better")
        self.assertEqual(pob.verdict(res(ehp=2.0, dps=-1.9)), "better")

    def test_big_drop_is_sidegrade(self):
        self.assertEqual(pob.verdict(res(dps=10, ehp=-2.5)), "sidegrade")
        self.assertEqual(pob.verdict(res(dps=1.0)), "sidegrade")

    def test_worse(self):
        self.assertEqual(pob.verdict(res(dps=-1, ehp=0)), "worse")
        self.assertEqual(pob.verdict(res()), "worse")
        self.assertEqual(pob.verdict(res(ms=3)), "sidegrade")    # лише швидкість — не «гірше»

    def test_hard_flags(self):
        self.assertEqual(pob.verdict(res(dps=20, capsLost=["Fire"])), "worse")
        self.assertEqual(pob.verdict(res(dps=20, reqMissing=[{"attr": "Str", "need": 28}])), "worse")
        r = res(dps=20)
        r["new"]["SpiritUnreserved"] = -5
        self.assertEqual(pob.verdict(r), "worse")
        r["base"]["SpiritUnreserved"] = -10     # і так було від'ємне, предмет не гіршає
        self.assertEqual(pob.verdict(r), "better")

    def test_unknown(self):
        self.assertEqual(pob.verdict({"error": "unknown_base"}), "unknown")
        self.assertEqual(pob.verdict(None), "unknown")


class Summary(unittest.TestCase):
    def tearDown(self):
        i18n.set_lang("uk")

    def test_uk(self):
        r = res(dps=4.8, life=85, base={"MissingFireResist": 0, "MissingColdResist": 0, "MissingLightningResist": 0,
                                         "SpiritUnreserved": 0},
                reqMissing=[])
        lines = pob.summary_lines(r, "uk")
        self.assertEqual(lines[0], "✓ Краще (броня): +4,8% DPS · +85 Life")
        self.assertEqual(lines[1], "Рези: кап тримається")

    def test_flags_line_and_en(self):
        r = res(dps=4.8, capsLost=["Fire"], reqMissing=[{"attr": "Str", "need": 28}], unparsed=["x"])
        uk = pob.summary_lines(r)
        self.assertTrue(uk[0].startswith("✗ Гірше (броня)"))
        self.assertEqual(uk[1], "Рези нижче капу: Fire · Str −28")
        self.assertEqual(uk[2], "Не розпізнано рядків: 1")
        en = pob.summary_lines(r, "en")
        self.assertEqual(en[0], "✗ Worse (body armour): +4.8% DPS")
        self.assertEqual(en[1], "Res below cap: Fire · Str −28")
        self.assertEqual(i18n.LANG, "uk")

    def test_error(self):
        self.assertEqual(pob.summary_lines({"error": "unknown_base"}), ["Не впізнав базу предмета"])
        self.assertEqual(pob.summary_lines({"error": "weird"}), ["Помилка PoB: weird"])

    def test_decode_pob_code(self):
        import base64
        import zlib
        code = base64.urlsafe_b64encode(zlib.compress(b"<PathOfBuilding2/>")).decode().rstrip("=")
        self.assertEqual(pob.decode_pob_code(code), "<PathOfBuilding2/>")


LUAJIT = shutil.which("luajit")
POB_READY = os.path.isdir(os.path.join(pob.POB_DIR, "src")) and os.path.isfile(os.path.join(pob.POB_DIR, "passives.lua"))


# У CI (ubuntu, luajit з apt) PoB не стартує — інтеграційний тест ганяємо на пристрої (POB_INTEGRATION=1 у CI вмикає примусово)
@unittest.skipUnless(LUAJIT and POB_READY and (not os.environ.get("CI") or os.environ.get("POB_INTEGRATION")),
                     "потрібні luajit і bin/pob (tools/fetch_pob.sh); у CI — лише з POB_INTEGRATION=1")
class Integration(unittest.TestCase):
    BUILD = {"ascendancy": "Witch1",
             "passives": [{"id": x} for x in ("energy_shield34_", "energy_shield11", "remnant14", "spell_criticals2__",
                                              "energy_shield39", "witch_sorceress_notable2", "attributes1")],
             "skills": [{"id": "Metadata/Items/Gems/SkillGemSpark",
                         "support_skills": [{"id": "Metadata/Items/Gems/SupportGemControlledDestruction"}]},
                        {"id": "Metadata/Items/Gems/SkillGemFrostWall"}]}

    def test_compare_flow(self):
        async def run():
            s = pob.PobServer()
            try:
                self.assertTrue(await s.start(), s._errtail[-5:])
                self.assertEqual((await s.ping()).get("pong"), True)
                r = await s.ensure_build(self.BUILD, 20, "Witch")
                self.assertIsNone(r.get("error"), r)
                self.assertEqual(r["class"], "Witch")
                self.assertGreater(r["passives"], 5)
                self.assertEqual((await s.ensure_build(self.BUILD, 20, "Witch")).get("cached"), True)
                c = await s.compare(NEW, OLD)
                self.assertIsNone(c.get("error"), c)
                self.assertEqual(c["slot"], "Body Armour")
                self.assertEqual(c["replacing"], "Chain Mail")
                self.assertEqual(c["item"]["base"], "Hermit Garb")
                self.assertGreater(c["delta"]["ColdResist"], 0)
                self.assertGreater(c["delta"]["EnergyShield"], 0)
                self.assertIn(c["verdict"], ("better", "sidegrade", "worse"))
                self.assertTrue(c["summary"])
                bad = await s.compare("Rarity: Magic\nFOO BAR OF BAZ\n--------\n+5 TO STRENGTH")
                self.assertEqual(bad["error"], "unknown_base")
            finally:
                await s.stop()
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
