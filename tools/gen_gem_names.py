"""Офіційні назви гемів PoE2: ідентифікатор (останній сегмент Metadata/...) → назва в грі.

Джерело: repoe-fork (дані гри, base_items). Запуск після патчів гри:
    python tools/gen_gem_names.py   →  py_modules/gem_names.json
"""
import json
import os
import urllib.request

URL = "https://repoe-fork.github.io/poe2/base_items.min.json"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "py_modules", "gem_names.json")

req = urllib.request.Request(URL, headers={"User-Agent": "PoE2-Companion build tool"})
data = json.load(urllib.request.urlopen(req, timeout=60))
names = {}
for gid, item in data.items():
    if "/Gem" not in gid or not item.get("name"):
        continue
    if "Gem" not in str(item.get("item_class") or ""):
        continue
    names[gid.rsplit("/", 1)[-1]] = item["name"]
with open(OUT, "w", encoding="utf-8", newline="\n") as f:
    json.dump(dict(sorted(names.items())), f, ensure_ascii=False, separators=(",", ":"))
print(len(names), "->", OUT)
