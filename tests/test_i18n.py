"""Кожен t("…") у коді має англійський переклад, а змінні {x} збігаються."""
import ast
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))
import i18n  # noqa: E402
from i18n_en import EN as PY_EN  # noqa: E402

CYR = re.compile(r"[А-Яа-яІіЇїЄєҐґ]")
VARS = re.compile(r"\{(\w+)\}")


def _py_keys():
    keys = []
    for name in ["main.py"] + [os.path.join("py_modules", f) for f in os.listdir(os.path.join(ROOT, "py_modules"))]:
        if not name.endswith(".py") or name.endswith(("i18n.py", "i18n_en.py")):
            continue
        tree = ast.parse(open(os.path.join(ROOT, name), encoding="utf-8").read())
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", None) in ("_t", "t") and n.args \
                    and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
                keys.append((name, n.args[0].value))
    return keys


def _ts_keys():
    # усі модулі інтерфейсу (з 1.10 частину index.tsx винесено в logic.ts, filtertab.tsx, watch.ts…)
    d = os.path.join(ROOT, "src")
    src = "\n".join(open(os.path.join(d, n), encoding="utf-8").read() for n in sorted(os.listdir(d))
                    if n.endswith((".ts", ".tsx")) and n != "i18n_en.ts")
    out = []
    for m in re.finditer(r'\bt\(\s*("(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\$]|\\.)*`)', src):
        lit = m.group(1)
        out.append(ast.literal_eval(lit) if lit[0] != "`" else lit[1:-1])
    return out


def _ts_en():
    src = open(os.path.join(ROOT, "src", "i18n_en.ts"), encoding="utf-8").read()
    body = src[src.index("{") + 1:src.rindex("}")]
    d = {}
    for m in re.finditer(r'^\s*("(?:[^"\\]|\\.)*")\s*:\s*("(?:[^"\\]|\\.)*")\s*,?\s*$', body, re.M):
        d[ast.literal_eval(m.group(1))] = ast.literal_eval(m.group(2))
    return d


class I18n(unittest.TestCase):
    def test_python_keys_translated(self):
        miss = [(f, k) for f, k in _py_keys() if CYR.search(k) and k not in PY_EN]
        self.assertEqual(miss, [])

    def test_python_vars_match(self):
        bad = [k for k, v in PY_EN.items() if set(VARS.findall(k)) != set(VARS.findall(v))]
        self.assertEqual(bad, [])

    def test_python_en_has_no_cyrillic(self):
        self.assertEqual([v for v in PY_EN.values() if CYR.search(v)], [])

    def test_ts_keys_translated(self):
        en = _ts_en()
        miss = [k for k in _ts_keys() if CYR.search(k) and k not in en]
        self.assertEqual(miss, [])

    def test_ts_vars_match_and_no_cyrillic(self):
        en = _ts_en()
        self.assertEqual([k for k, v in en.items() if set(VARS.findall(k)) != set(VARS.findall(v))], [])
        self.assertEqual([v for v in en.values() if CYR.search(v)], [])

    def test_overlay_view_and_guide_en(self):
        import poe2c as P
        st = {"running": True, "zone": "Clearfell", "level": 5, "level_guess": True,
              "guide": {"act": 1, "tips": ["a"], "rewards": ["x"]},
              "stage": {"name": "Lvl 1-23 - Starter", "file": "f"},
              "tracker": {"now": [{"name": "Spark"}], "soon": [{"from": 8, "name": "Flame Wall"}]}}
        mp = {"running": True, "in_map": True, "zone": "Savannah",
              "maps": {"maps": 3, "avg_s": 300, "deaths": 1}, "tracker": {"approx": True, "all": []}}
        try:
            i18n.set_lang("en")
            out = [P.overlay_view(st), P.overlay_view(mp),
                   P.overlay_view({"running": True, "zone": "Somewhere", "area_level": 33})]
            text = " | ".join([t_ + " / " + " / ".join(ls) for t_, ls in out])
            self.assertIsNone(CYR.search(text), text)
            self.assertIn("Reward: x", text)
            g = P.zone_guide("Clearfell")
            self.assertIsNone(CYR.search(" ".join(g["tips"] + g["rewards"])), g)
        finally:
            i18n.set_lang("uk")
        self.assertIn("Бос", " ".join(P.zone_guide("Clearfell")["tips"]))

    def test_edge_whitespace_matches(self):
        """Пробіл на початку/в кінці ключа має бути й у перекладі — інакше речення злипаються."""
        def edge(x):
            return (x[:1].isspace(), x[-1:].isspace())
        bad = [k for d in (PY_EN, _ts_en()) for k, v in d.items() if edge(k) != edge(v)]
        self.assertEqual(bad, [])

    def test_single_pass_substitution(self):
        try:
            i18n.set_lang("uk")
            self.assertEqual(i18n.t("{a} і {b}", a="{b}", b="x"), "{b} і x")
        finally:
            i18n.set_lang("uk")

    def test_switch(self):
        try:
            self.assertEqual(i18n.set_lang("english"), "en")
            self.assertEqual(i18n.t("невідомий {x}", x=1), "невідомий 1")
            self.assertEqual(i18n.set_lang("uk"), "uk")
        finally:
            i18n.set_lang("uk")


if __name__ == "__main__":
    unittest.main()
