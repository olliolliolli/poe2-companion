"""Класи баз зброї й другої руки PoE2: «Corroded Longsword» → «Two Hand Sword».

Джерело: repoe-fork (дані гри, base_items). Запуск після патчів гри:
    python tools/gen_base_classes.py   ->  py_modules/base_classes.json
"""
import json
import os
import urllib.request

URL = "https://repoe-fork.github.io/poe2/base_items.min.json"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules", "base_classes.json")
KEEP = ("Sword", "Axe", "Mace", "Dagger", "Claw", "Spear", "Flail", "Bow", "Crossbow", "Staff", "Quarterstaff",
        "Wand", "Sceptre", "Shield", "Buckler", "Focus", "Quiver", "Talisman", "Trap")

req = urllib.request.Request(URL, headers={"User-Agent": "PoE2-Companion build tool"})
data = json.load(urllib.request.urlopen(req, timeout=60))
out = {}
for item in data.values():
    name, cls = item.get("name"), str(item.get("item_class") or "")
    if name and any(k in cls for k in KEEP) and "Gem" not in cls:
        out[name] = cls
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    json.dump(dict(sorted(out.items())), f, ensure_ascii=False, separators=(",", ":"))
print(len(out), "->", OUT)
