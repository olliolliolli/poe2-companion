import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import poe2c as P  # noqa: E402
import items as IT  # noqa: E402
import pricing as PR  # noqa: E402

IDX = {
    "explicit": {
        "# to maximum life": [["explicit.stat_3299347043", False]],
        "#% increased evasion rating": [["explicit.stat_2106365538", False], ["explicit.stat_124859000", True]],
        "#% to cold resistance": [["explicit.stat_4220027924", False]],
        "#% increased attack speed": [["explicit.stat_681332047", False]],
    }
}
RARE = """Item Class: Body Armours
Rarity: Rare
Doom Shell
Advanced Rogue Garb
--------
Item Level: 52
--------
+24% to Fire Resistance (rune)
--------
+87 to maximum Life
+31% to Cold Resistance
+10% to all Elemental Resistances
15% increased Evasion Rating
"""


class Pricing(unittest.TestCase):
    def setUp(self):
        P.set_home(tempfile.mkdtemp())
        p = mock.patch.object(PR, "stats_index", return_value=IDX)
        p.start()
        self.addCleanup(p.stop)

    def test_query_pseudo_local_and_rune_skip(self):
        q, used = PR.build_query(IT.parse_item(RARE))
        stats = q["query"]["stats"]
        ps = {f["id"]: f["value"]["min"] for f in stats[0]["filters"]}
        self.assertEqual(ps["pseudo.pseudo_total_life"], 78)                       # 87 × 0.9
        self.assertEqual(ps["pseudo.pseudo_total_elemental_resistance"], 54)       # (31 + 30) × 0.9, без руни
        self.assertEqual([f["id"] for f in stats[1]["filters"]], ["explicit.stat_124859000"])   # (Local) для броні
        self.assertEqual(q["query"]["filters"]["type_filters"]["filters"]["category"]["option"], "armour.chest")
        self.assertNotIn("+24% to Fire Resistance", used)

    def test_unknown_class_and_unidentified(self):
        self.assertEqual(PR.build_query({"cls": "Relics?", "mods": ["x"]})[0], None)
        self.assertEqual(PR.build_query({"cls": "Body Armours", "unidentified": True, "mods": []})[0], None)

    def test_rate_headers_block_before_limit(self):
        PR._note("search", {"X-Rate-Limit-Ip": "5:10:60,15:60:300", "X-Rate-Limit-Ip-State": "4:10:0,1:60:0"})
        with self.assertRaises(PR.RateLimited):
            PR._gate("search")

    def test_rate_active_restriction(self):
        PR._note("fetch", {"X-Rate-Limit-Ip": "12:4:10", "X-Rate-Limit-Ip-State": "1:4:37"})
        self.assertGreater(PR._limits()["blocked"]["fetch"], time.time() + 30)
        PR._gate("search")                                     # блок fetch не блокує пошук

    def test_in_ex_divine_primary(self):
        d = {"core": {"primary": "divine", "rates": {"exalted": 56.0}},
             "lines": [{"id": "divine", "primaryValue": 1}, {"id": "chaos", "primaryValue": 0.04}]}
        m, mul = PR._in_ex(d)
        self.assertEqual((m["divine"], round(m["chaos"], 2), mul), (56.0, 2.24, 56.0))

    def test_fmt(self):
        r = {"divine": 56.0}
        self.assertEqual(PR.fmt_ex(12, 15, r), "~12–15 ex")
        self.assertEqual(PR.fmt_ex(2.9, 2.9, r), "~2.9 ex")
        self.assertEqual(PR.fmt_ex(70, 84, r), "~1.2–1.5 div")

    def test_ssf_and_normal(self):
        self.assertFalse(PR.price_item({"rarity": "Rare"}, "SSF Conquerors of Wraeclast")["ok"])
        self.assertFalse(PR.price_item({"rarity": "Normal"}, "Standard")["ok"])

    def test_rare_flow_with_mocked_market(self):
        calls = []

        def fake_req(url, body=None, kind=None, **kw):
            calls.append(kind)
            if kind == "search":
                return {"id": "abc", "total": 40, "result": [str(i) for i in range(12)]}
            return {"result": [{"listing": {"price": {"amount": a, "currency": "exalted"}}} for a in (2, 3, 3, 4, 5, 6, 9, 10, 12, 50)]}
        with mock.patch.object(PR, "_req", fake_req), mock.patch.object(PR, "ex_rates", return_value={"exalted": 1.0, "divine": 56.0}):
            r = PR.price_item(IT.parse_item(RARE), "Conquerors of Wraeclast")
        self.assertEqual(calls, ["search", "fetch"])
        self.assertEqual(r["text"], "від ~3–5 ex")
        self.assertIn("40 у продажу", r["detail"])


class ReviewFixes(unittest.TestCase):
    def setUp(self):
        P.set_home(tempfile.mkdtemp())
        p = mock.patch.object(PR, "stats_index", return_value={"explicit": {
            "# to level of all projectile skills": [["explicit.stat_proj", False]],
            "#% to cold resistance": [["explicit.stat_cold", False]]}})
        p.start()
        self.addCleanup(p.stop)

    def q(self, text):
        return PR.build_query(IT.parse_item(text))[0]

    def head(self, cls="Rings", rarity="Rare"):
        return f"Item Class: {cls}\nRarity: {rarity}\nX\nGold Ring\n--------\nItem Level: 70\n--------\n"

    def pseudo(self, q):
        return {f["id"]: f["value"]["min"] for f in q["query"]["stats"][0]["filters"]}

    def test_implicit_and_explicit_same_text(self):
        q = self.q(self.head() + "+20% to Cold Resistance (implicit)\n--------\n+20% to Cold Resistance\n+40 to maximum Life\n")
        self.assertEqual(self.pseudo(q)["pseudo.pseudo_total_elemental_resistance"], 18)

    def test_allies_not_counted_and_hybrid(self):
        q = self.q(self.head() + "Allies in your Presence have +15% to all Elemental Resistances\n"
                   "+20% to Fire and Cold Resistances\n+40 to maximum Life\n")
        self.assertEqual(self.pseudo(q)["pseudo.pseudo_total_elemental_resistance"], 36)    # 40 × 0.9

    def test_small_values_exact(self):
        q = self.q(self.head("Quivers") + "+3 to Level of all Projectile Skills\n")
        self.assertEqual(q["query"]["stats"][-1]["filters"][0]["value"]["min"], 3)

    def test_magic_rarity_and_uncorrupted(self):
        q = self.q(self.head(rarity="Magic") + "+40 to maximum Life\n")
        f = q["query"]["filters"]
        self.assertEqual(f["type_filters"]["filters"]["rarity"]["option"], "magic")
        self.assertEqual(f["misc_filters"]["filters"]["corrupted"]["option"], "false")

    def test_bracket_markup(self):
        it = IT.parse_item(self.head() + "+20% to [Resistances|Cold Resistance]\n+40 to maximum [Life]\n")
        self.assertIn("+20% to Cold Resistance", it["mods"])
        self.assertIn("+40 to maximum Life", it["mods"])

    def test_future_clock_no_block(self):
        PR._save_limits({"last": {"search": time.time() + 9999}})
        PR._gate("search")

    def test_html_instead_of_json(self):
        class R:
            headers = {}

            def read(self, n):
                return b"<html>Just a moment</html>"

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        with mock.patch.object(PR, "_opener", return_value=mock.Mock(open=lambda *a, **k: R())):
            with self.assertRaises(RuntimeError) as e:
                PR._req("https://poe.ninja/x")
        self.assertIn("не JSON", str(e.exception))

    def test_normal_item_quiet(self):
        self.assertTrue(PR.price_item({"rarity": "Normal"}, "Standard").get("quiet"))
        self.assertEqual(PR.fmt_ex(0.01, 0.02, {}), "<0.1 ex")


if __name__ == "__main__":
    unittest.main()
