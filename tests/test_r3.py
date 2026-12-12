import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules"))
import r3watch as R3  # noqa: E402
import tipocr as TO  # noqa: E402


def L(text, x, y, w=200, h=16):
    return {"text": text, "x": x, "y": y, "w": w, "h": h}


# рядки першого проходу зі справжнього знімка порівняння (Chain Mail надітий ↔ Thorny Hermit Garb)
FRAME = [
    L("INVENTORY", 906, 99, 109),
    L("CHAIN MAIL", 940, 485, 142, 18),
    L("THORNY HERMIT GARB OF THE SEAL", 1363, 485, 405, 18),
    L("ARMOUR: ITEM LEVEL 1", 928, 530, 220),
    L("BODY ARMOUR: ITEM LEVEL 3", 1427, 530, 278),
    L("ARMOUR: 25", 952, 557, 117),
    L("EVASION RATING 16", 1469, 557, 196),
    L("EVASION RATING: 16", 906, 573, 204),
    L("ENERGY SHIELD: 16", 1478, 583, 178),
    L("EQUIPPED", 971, 621, 80, 17),
    L("PREFIX", 1229, 620, 51, 14),
    L("(1-2) TO 4(3-4) PHYSICAL THORNS DAMAGE 17", 1391, 620, 513, 21),
    L("SUFFIX", 1228, 647, 52, 13),
    L("+9(6-10)% TO", 1438, 646, 150, 22),
    L("Equip", 1565, 696, 55, 21),
    L("INSPECT MODE", 878, 1092, 165, 18),
]


class Tooltips(unittest.TestCase):
    def test_finds_equipped_and_new(self):
        tips = TO.find_tooltips(FRAME)
        self.assertEqual(len(tips), 2)
        eq = [t for t in tips if t["equipped"]]
        new = [t for t in tips if not t["equipped"]]
        self.assertEqual(len(eq), 1)
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]["ilvl"], 3)
        self.assertEqual(new[0]["cls"], "Body Armour")
        # вирізки не перекриваються (мітки PREFIX/SUFFIX сусіда не потрапляють у надітий)
        ex, _, ew, _ = eq[0]["box"]
        nx, _, _, _ = new[0]["box"]
        self.assertLessEqual(ex + ew, nx)

    def test_no_compare_frame(self):
        self.assertEqual([t for t in TO.find_tooltips(FRAME[:1] + FRAME[-1:])], [])

    def test_item_text_from_ocr_lines(self):
        lines = ["THORNY HERMIT GARB OF THE SEAL wee", "BODY ARMOUR: ITEM LEVEL 3", "EVASION RATING: 16",
                 "ENERGY SHIELD: 16", "PREFIX 2(1-2) TO 4(3-4) PHYSICAL THORNS DAMAGE T7",
                 "SUFFIX +9(6-10)% TO COLD RESISTANCE 17", "x) Equip"]
        txt = TO.to_item_text("Magic", lines)
        self.assertEqual(txt.splitlines(), [
            "Rarity: Magic", "THORNY HERMIT GARB OF THE SEAL", "--------", "BODY ARMOUR: ITEM LEVEL 3",
            "EVASION RATING: 16", "ENERGY SHIELD: 16", "--------",
            "2(1-2) TO 4(3-4) PHYSICAL THORNS DAMAGE", "+9(6-10)% TO COLD RESISTANCE"])

    def test_equipped_noise(self):
        lines = ["SHORTSWORD ;", "PREFIX", "ONE HAND SWORD: ITEM LEVEL 1 SUFFIX", "an PHYSICAL DAMAGE: 6-9",
                 "ARMOUR: 25 ‘", "° EQUIPPED: WEAPON SET I"]
        txt = TO.to_item_text("Normal", lines)
        self.assertEqual(txt.splitlines(), ["Rarity: Normal", "SHORTSWORD", "--------",
                                            "ONE HAND SWORD: ITEM LEVEL 1", "PHYSICAL DAMAGE: 6-9", "ARMOUR: 25"])

    def test_rarity_colours(self):
        self.assertEqual(TO.rarity_of_rgb((140, 140, 250)), "Magic")
        self.assertEqual(TO.rarity_of_rgb((250, 248, 120)), "Rare")
        self.assertEqual(TO.rarity_of_rgb((180, 100, 40)), "Unique")
        self.assertEqual(TO.rarity_of_rgb((210, 210, 205)), "Normal")


class Pad(unittest.TestCase):
    def test_presses(self):
        ev = lambda t, c, v: struct.pack("llHHi", 0, 0, t, c, v)   # noqa: E731
        data = ev(1, 318, 1) + ev(0, 0, 0) + ev(1, 318, 2) + ev(1, 318, 0) + ev(1, 304, 1) + ev(1, 318, 1)
        self.assertEqual(R3.presses(data), 2)
        self.assertEqual(R3.presses(data[:10]), 0)

    def test_find_pads(self):
        with tempfile.TemporaryDirectory() as d:
            for n, (vid, pid) in {"event18": ("28de", "11ff"), "event2": ("17ef", "e310"), "event21": ("28DE", "11FF")}.items():
                os.makedirs(os.path.join(d, n, "device", "id"))
                for name, val in (("vendor", vid), ("product", pid)):
                    with open(os.path.join(d, n, "device", "id", name), "w") as f:
                        f.write(val + "\n")
            self.assertEqual(R3.find_pads(d), ["/dev/input/event18", "/dev/input/event21"])


if __name__ == "__main__":
    unittest.main()
