"""Виправлення аудиту 1.9.0 → 1.9.1: рекомендація фільтра, етапи Endgame, гліфи оверлею, кеш процесу гри, шепіт покупця."""
import ast
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "py_modules"))
import poe2c as P  # noqa: E402

CUR = {"strictness": "1-REGULAR", "style": "DEFAULT", "name": "NeverSink's filter 2 - 1-REGULAR"}


class FilterSuggestion(unittest.TestCase):
    def test_level_from_last_session_is_not_trusted(self):        # B3
        st = {"running": True, "level": 82, "level_guess": True}
        self.assertIsNone(P.filter_suggestion(st, CUR))
        st["in_map"] = True                                         # мапа — це вже точно ендгейм
        self.assertEqual(P.filter_suggestion(st, CUR)["target"], "4-VERY-STRICT")
        self.assertEqual(P.filter_suggestion({"running": True, "level": 82}, CUR)["target"], "4-VERY-STRICT")

    def test_other_filter_selected_in_game(self):                   # B4
        st = {"running": True, "level": 70}
        self.assertIsNone(P.filter_suggestion(st, CUR, selected="MyOwn.filter"))
        self.assertEqual(P.filter_suggestion(st, CUR, selected="neversink's FILTER 2 - 1-regular.filter")["target"],
                         "3-STRICT")                                # регістр не важить
        self.assertEqual(P.filter_suggestion(st, CUR, selected="")["target"], "3-STRICT")    # конфігу ще нема
        self.assertEqual(P.filter_suggestion(st, CUR)["target"], "3-STRICT")


REAL = ["Lvl 46-65 - Trinity Cyclone - Worldcu", "Early Endgame - Trinity Cyclone - Wor",
        "Endgame - Trinity Cyclone - Worldcutter"]


class StageForEndgame(unittest.TestCase):                           # B9
    def _stage(self, level, names):
        builds = [{"name": n, "file": n + ".build"} for n in names]
        with mock.patch.object(P, "list_builds", return_value=builds):
            st = P.stage_for(level, "/docs")
        return st and st["name"]

    def test_real_names(self):
        for order in (REAL, list(reversed(REAL))):                  # порядок списку (час зміни файлу) не важить
            self.assertEqual(self._stage(64, order), REAL[0])
            self.assertEqual(self._stage(65, order), REAL[1])
            self.assertEqual(self._stage(80, order), REAL[1])
            self.assertEqual(self._stage(90, order), REAL[2])

    def test_early_only(self):
        self.assertEqual(self._stage(90, REAL[:2]), REAL[1])        # повного Endgame нема — лишається Early
        self.assertEqual(self._stage(70, [REAL[2]]), REAL[2])


def _overlay_fix():
    """fix() з overlay.py разом з таблицею _GLYPH — без запуску GTK."""
    with open(os.path.join(ROOT, "py_modules", "overlay.py"), encoding="utf-8") as f:
        src = f.read()
    body = [n for n in ast.parse(src).body
            if (isinstance(n, ast.FunctionDef) and n.name == "fix")
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "_GLYPH" for t in n.targets))]
    ns = {}
    exec(compile(ast.Module(body=body, type_ignores=[]), "overlay.py", "exec"), ns)
    return ns["fix"]


def _strings(x):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _strings(k)
            yield from _strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from _strings(v)


class OverlayGlyphs(unittest.TestCase):                             # B2
    BAD = "★→≥≈"

    def test_fix(self):
        fix = _overlay_fix()
        self.assertEqual(fix("★ +2 → ≥5 ≈3"), "• +2 -> >=5 ~3")
        self.assertEqual(fix(None), "")

    def test_all_data_strings_drawable(self):
        fix = _overlay_fix()
        n = 0
        for name in ("quest_bonus.json", "campaign.json"):
            with open(os.path.join(ROOT, "py_modules", name), encoding="utf-8") as f:
                data = json.load(f)
            for s in _strings(data):
                n += 1
                out = fix(s)
                self.assertFalse(any(c in out for c in self.BAD), (name, s, out))
        self.assertGreater(n, 50)

    def test_overlay_lines_uk_en(self):
        import i18n
        fix = _overlay_fix()
        zones = [z for z in P.load_json(os.path.join(ROOT, "py_modules", "quest_bonus.json"), {}) if not z.startswith("_")]
        try:
            for lang in ("uk", "en"):
                i18n.set_lang(lang)
                for z in zones:
                    title, lines = P.overlay_view({"running": True, "zone": z, "level": 10})
                    for s in [title] + lines:
                        self.assertFalse(any(c in fix(s) for c in self.BAD), (lang, z, s))
        finally:
            i18n.set_lang("uk")


class GameRunningCache(unittest.TestCase):                          # B8
    def setUp(self):
        self.proc = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.proc, True)
        for pid, cmd in (("1", b"/sbin/init"), ("4242", b"Z:\\...\\Path of Exile 2\\PathOfExileSteam.exe\0")):
            os.makedirs(os.path.join(self.proc, pid))
            with open(os.path.join(self.proc, pid, "cmdline"), "wb") as f:
                f.write(cmd)
        self.scans = 0
        real = P._scan_game

        def counting():
            self.scans += 1
            return real()
        for p in (mock.patch.object(P, "_PROC", self.proc), mock.patch.object(P, "_scan_game", counting),
                  mock.patch.object(P, "_proc_start", return_value=123.0),
                  mock.patch.dict(P._GR, {"pid": 0, "t": 0.0, "miss_at": 0.0})):
            p.start()
            self.addCleanup(p.stop)

    def test_same_pid_without_rescan(self):
        self.assertEqual(P.game_running(), {"pid": 4242, "t": 123.0})
        self.assertEqual(P.game_running(), {"pid": 4242, "t": 123.0})
        self.assertEqual(P.game_running(0), {"pid": 4242, "t": 123.0})
        self.assertEqual(self.scans, 1)                              # далі — лише один cmdline знайденого pid

    def test_closed_game_and_miss_age(self):
        P.game_running()
        shutil.rmtree(os.path.join(self.proc, "4242"))
        self.assertIsNone(P.game_running())                          # pid зник — одразу повний обхід
        self.assertEqual(self.scans, 2)
        self.assertIsNone(P.game_running())                          # гри нема: не частіше ніж раз на 2 с
        self.assertEqual(self.scans, 2)
        self.assertIsNone(P.game_running(0))                         # max_miss_age=0 — свіжа відповідь
        self.assertEqual(self.scans, 3)
        P._GR["miss_at"] = time.monotonic() - 3
        self.assertIsNone(P.game_running())
        self.assertEqual(self.scans, 4)

    def test_game_started_seen_with_fresh_check(self):
        shutil.rmtree(os.path.join(self.proc, "4242"))
        self.assertIsNone(P.game_running())
        os.makedirs(os.path.join(self.proc, "777"))
        with open(os.path.join(self.proc, "777", "cmdline"), "wb") as f:
            f.write(b"C:\\Path of Exile 2\\PathOfExile.exe")
        self.assertIsNone(P.game_running())                          # кеш промаху ще діє
        self.assertEqual(P.game_running(0)["pid"], 777)


class GemPrice(unittest.TestCase):
    def test_plain_gem_quiet_without_full_scan(self):
        import pricing as PR
        gem = {"rarity": "Gem", "cls": "Skill Gems", "name": "Spark"}
        with mock.patch.object(PR, "price_stack", return_value={"ok": True, "text": "Немає на poe.ninja"}) as ps:
            r = PR.price_item(gem, "Fate of the Vaal")
        self.assertTrue(r.get("quiet"))
        self.assertEqual(ps.call_args[0][2], ("LineageSupportGems",))   # один розділ, не всі 13
        with mock.patch.object(PR, "price_stack", return_value={"ok": True, "text": "3 ex", "ex": 3}):
            self.assertEqual(PR.price_item(dict(gem, cls="Support Gems"), "X")["ex"], 3)    # Lineage-сапорт
        with mock.patch.object(PR, "price_stack", return_value={"ok": True, "text": "1 ex", "ex": 1}) as ps:
            PR.price_item({"rarity": "Currency", "cls": "Uncut Skill Gems", "name": "Uncut Skill Gem"}, "X")
        self.assertEqual(len(ps.call_args[0]), 2)                        # Uncut — як і раніше, усі розділи


class TradeWhisper(unittest.TestCase):
    def test_guild_tag_and_fraction_price(self):
        line = ('2026/12/13 18:01:02 123 abc [INFO Client 456] @From <TAG> Name: Hi, I would like to buy your '
                'Grim Bane, Rusted Greathelm listed for 1.5 divine in Fate of the Vaal '
                '(stash tab "~price 1.5 divine"; position: left 10, top 2)')
        w = P.parse_client([line])["whispers"]
        self.assertEqual(w[0]["who"], "Name")
        tr = P.trade_request(w[0]["msg"])
        self.assertEqual((tr["item"], tr["price"], tr["league"], tr["tab"], tr["x"], tr["y"]),
                         ("Grim Bane, Rusted Greathelm", "1.5 divine", "Fate of the Vaal", "~price 1.5 divine", "10", "2"))


if __name__ == "__main__":
    unittest.main()
