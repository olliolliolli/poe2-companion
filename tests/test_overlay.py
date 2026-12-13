import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import poe2c as P  # noqa: E402


class OverlayView(unittest.TestCase):
    def test_not_running_is_empty(self):
        self.assertEqual(P.overlay_view({"found": True, "running": False}), ("", []))

    def test_campaign_zone_with_build(self):
        st = {"running": True, "zone": "Clearfell", "level": 5,
              "guide": {"act": 1, "tips": ["a", "b", "c"], "rewards": ["x"]},
              "stage": {"name": "Lvl 1-23 - Starter", "file": "f"},
              "tracker": {"now": [{"name": "Spark", "supports": ["Arc Support", "Pierce"]}, {"name": "Shroud", "supports": []}],
                          "soon": [{"from": 8, "name": "Flame Wall", "supports": []},
                                   {"from": 23, "name": "Spark", "supports": ["Overcharge"], "upgrade": True}]}}
        title, lines = P.overlay_view(st)
        self.assertEqual(title, "Акт 1 · Clearfell")
        self.assertTrue(lines[0].startswith("★ +10% до опору холоду"))      # постійний бонус Clearfell — першим
        self.assertEqual(lines[1:3], ["a", "Нагорода: x"])
        self.assertIn("Рівень 5 · Lvl 1-23", lines)
        self.assertIn("• Spark: Arc Support, Pierce", lines)      # без prio (дані трекера без пріоритету)
        self.assertIn("• Shroud", lines)
        st["tracker"]["now"] = P.gem_priority(st["tracker"]["now"], {"Shroud": 3})
        _, lines = P.overlay_view(st)
        self.assertIn("1. Spark (качай першим): Arc Support, Pierce", lines)
        self.assertIn("2. Shroud", lines)
        self.assertIn("Далі з 8: Flame Wall", lines)
        self.assertIn("Далі з 23: Spark + сапорти Overcharge", lines)

    def test_map(self):
        st = {"running": True, "in_map": True, "zone": "Savannah", "level": 70,
              "maps": {"maps": 3, "avg_s": 300, "deaths": 1}, "tracker": {"approx": True, "all": []}}
        title, lines = P.overlay_view(st)
        self.assertEqual(title, "Мапа: Savannah")
        self.assertEqual(lines[0], "Мап за сесію: 3 · ~5 хв/мапу · смертей: 1")
        self.assertFalse(any(x.startswith("Геми") for x in lines))

    def test_unknown_zone_level(self):
        title, _ = P.overlay_view({"running": True, "zone": "Somewhere", "area_level": 33, "town": False})
        self.assertEqual(title, "Somewhere · рівень зони 33")


def _overlay_func(name):
    """Функція з overlay.py без запуску GTK (модуль одразу створює вікно)."""
    import ast
    import json
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules", "overlay.py"),
               encoding="utf-8").read()
    node = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == name)
    ns = {"json": json}
    exec(compile(ast.Module(body=[node], type_ignores=[]), "overlay.py", "exec"), ns)
    return ns[name]


class OverlayStdin(unittest.TestCase):
    def test_two_messages_in_one_chunk(self):
        split = _overlay_func("split_lines")
        msgs, rest = split(b'{"a":1}\n{"b":2}\n{"c"')
        self.assertEqual(msgs, [{"a": 1}, {"b": 2}])
        self.assertEqual(rest, b'{"c"')
        msgs, rest = split(rest + b':3}\nnot json\n')
        self.assertEqual((msgs, rest), ([{"c": 3}], b""))


class GearAndTrade(unittest.TestCase):
    def test_gear_lines(self):
        gear = [{"inv": "Weapon1", "base": "Corroded Longsword", "cls": "Two Hand Sword", "unique": "",
                 "mods": ["Adds 1 to 4 Physical Damage"], "slot": "Зброя"},
                {"inv": "Weapon2", "base": "Glass Shank", "cls": "Dagger", "unique": "", "mods": [], "slot": "x"},
                {"inv": "Amulet1", "base": "", "cls": "", "unique": "Ungil's Harmony", "mods": [], "slot": "Амулет"}]
        self.assertEqual(P.gear_lines(gear), [
            "Зброя: дворучний меч (Corroded Longsword) — Adds 1 to 4 Physical Damage",
            "2-й набір: кинджал (Glass Shank)",
            "Уніки: Ungil's Harmony (Амулет)"])

    def test_trade_request(self):
        tr = P.trade_request('Hi, I would like to buy your Viper Cap, Iron Hat listed for 5 exalted in Fate of the Vaal '
                             '(stash tab "Sell"; position: left 3, top 7)')
        self.assertEqual((tr["item"], tr["price"], tr["league"], tr["tab"], tr["x"], tr["y"]),
                         ("Viper Cap, Iron Hat", "5 exalted", "Fate of the Vaal", "Sell", "3", "7"))
        tr = P.trade_request("Hi, I'd like to buy your 1 Divine Orb for my 180 Exalted Orb in Standard.")
        self.assertEqual((tr["item"], tr["price"], tr["league"]), ("1 Divine Orb", "180 Exalted Orb", "Standard"))
        self.assertIsNone(P.trade_request("hi there"))


class QuestBonus(unittest.TestCase):
    def test_bonus_line_first(self):
        _, lines = P.overlay_view({"running": True, "zone": "Hunting Grounds", "level": 3})
        self.assertTrue(lines[0].startswith("★ +2 пасивки"), lines)

    def test_no_bonus_elsewhere_and_en(self):
        import i18n
        self.assertEqual(P.quest_bonus("Unknown Place"), [])
        try:
            i18n.set_lang("en")
            self.assertTrue(P.quest_bonus("Clearfell")[0].startswith("+10% Cold Resistance"))
        finally:
            i18n.set_lang("uk")


class FilterHint(unittest.TestCase):
    def test_suggestion(self):
        cur = {"strictness": "1-REGULAR", "style": "DEFAULT"}
        self.assertIsNone(P.filter_suggestion({"running": True, "level": 20}, cur))
        self.assertEqual(P.filter_suggestion({"running": True, "level": 47}, cur)["target"], "2-SEMI-STRICT")
        self.assertEqual(P.filter_suggestion({"running": True, "level": 60, "in_map": True}, cur)["target"], "3-STRICT")
        self.assertEqual(P.filter_suggestion({"running": True, "level": 82}, cur)["target"], "4-VERY-STRICT")
        self.assertIsNone(P.filter_suggestion({"running": True, "level": 70}, {"strictness": "3-STRICT"}))   # уже так
        self.assertIsNone(P.filter_suggestion({"running": False, "level": 90}, cur))
        self.assertIsNone(P.filter_suggestion({"running": True, "level": 90}, {}))                       # фільтра плагіна нема


if __name__ == "__main__":
    unittest.main()
