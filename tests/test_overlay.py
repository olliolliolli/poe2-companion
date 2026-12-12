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
        self.assertEqual(lines[:2], ["a", "Нагорода: x"])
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


if __name__ == "__main__":
    unittest.main()
