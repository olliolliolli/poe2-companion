"""PoE2 Companion · розбір тексту предмета (Ctrl+C у грі) і порівняння з порадами білда.

Точний «наскільки краще» рахує лише Path of Building — тут порівняння з тим, що радить автор білда:
рекомендований унікальний предмет, база, бажані моди, рівень, геми.
"""
import re

SEP = "--------"
NUM = re.compile(r"[+-]?\d+(?:\.\d+)?")
TAGS = re.compile(r"\s*\((implicit|rune|enchant|desecrated|fractured|crafted|augmented)\)\s*$", re.I)

# Item Class гри → слоти Build Planner
SLOTS = {
    "helmets": ["Helm1"], "body armours": ["BodyArmour1"], "gloves": ["Gloves1"], "boots": ["Boots1"],
    "amulets": ["Amulet1"], "rings": ["Ring1", "Ring2"], "belts": ["Belt1"],
    "life flasks": ["Flask1"], "mana flasks": ["Flask1"], "flasks": ["Flask1"], "charms": ["Charm1"],
    "shields": ["Weapon2", "Offhand1", "Offhand2"], "bucklers": ["Weapon2", "Offhand1", "Offhand2"],
    "foci": ["Weapon2", "Offhand1", "Offhand2"], "quivers": ["Weapon2", "Offhand1", "Offhand2"],
}
WEAPONS = ("mace", "sword", "axe", "bow", "crossbow", "wand", "stave", "staff", "quarterstave", "spear",
           "sceptre", "dagger", "claw", "flail", "talisman")
SLOT_UA = {"Weapon1": "зброя", "Weapon2": "друга рука", "Offhand1": "друга рука", "Offhand2": "друга рука",
           "Helm1": "шолом", "BodyArmour1": "броня", "Gloves1": "рукавиці", "Boots1": "чоботи",
           "Amulet1": "амулет", "Ring1": "кільце", "Ring2": "кільце", "Belt1": "пояс",
           "Flask1": "фласка", "Charm1": "чарм"}
STOP = {"to", "of", "the", "a", "an", "and", "your", "with", "for", "per", "increased", "reduced", "more",
        "less", "additional", "maximum", "adds", "gain", "gains", "on", "in", "while", "by", "is", "are", "you"}


def parse_item(text):
    """{cls, rarity, name, base, ilvl, req, mods[], corrupted} з тексту Ctrl+C."""
    blocks = [b.strip("\n") for b in text.replace("\r\n", "\n").split(SEP)]
    head = [ln.strip() for ln in blocks[0].split("\n") if ln.strip()]
    it = {"cls": "", "rarity": "", "name": "", "base": "", "ilvl": 0, "req": 0, "mods": [], "corrupted": False}
    rest = []
    for ln in head:
        if ln.startswith("Item Class:"):
            it["cls"] = ln.split(":", 1)[1].strip()
        elif ln.startswith("Rarity:"):
            it["rarity"] = ln.split(":", 1)[1].strip()
        else:
            rest.append(ln)
    if rest:
        it["name"] = rest[0]
        it["base"] = rest[1] if len(rest) > 1 else rest[0]
    for b in blocks[1:]:
        lines = [ln.strip() for ln in b.split("\n") if ln.strip()]
        if not lines:
            continue
        joined = " ".join(lines)
        m = re.search(r"Item Level:\s*(\d+)", joined)
        if m:
            it["ilvl"] = int(m.group(1))
            continue
        m = re.search(r"Requires:?.*?Level\s*(\d+)", joined)
        if m:
            it["req"] = int(m.group(1))
            continue
        if lines[0].startswith(("Requirements", "Quality", "Armour", "Evasion", "Energy Shield", "Physical Damage",
                                "Critical", "Attacks per", "Reload", "Block", "Spirit:", "Sockets", "Stack Size",
                                "Level:", "Requires")) or lines[0].endswith(":"):
            continue
        if lines == ["Corrupted"]:
            it["corrupted"] = True
            continue
        if any(ln.startswith(("Note:", "{", "\"")) for ln in lines):
            continue
        for ln in lines:
            if len(ln) < 120 and not ln.startswith("Place into") and not ln.startswith("Right click"):
                it["mods"].append(TAGS.sub("", ln))
    return it


def _words(s):
    return {w for w in re.findall(r"[a-z]+", NUM.sub(" ", s.lower())) if w not in STOP and len(w) > 2}


def _slots_for(cls):
    c = cls.lower()
    if c in SLOTS:
        return SLOTS[c]
    if any(w in c for w in WEAPONS):
        return ["Weapon1", "Weapon2"]
    return []


def _gem_id_name(gid):
    g = str(gid).rsplit("/", 1)[-1]
    g = re.sub(r"^(SkillGem|SupportGem|Support)", "", g)
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", g).replace("_", " ").strip().lower()


def _interval(x):
    li = x.get("level_interval") if isinstance(x, dict) else None
    if isinstance(li, list) and li:
        return int(li[0]), int(li[1]) if len(li) > 1 else 100
    return 1, 100


def _desired(note):
    """Перший рядок поради — база, далі «1. мод» / «- мод» — бажані моди."""
    lines = [ln.strip() for ln in re.sub(r"<[^<>{}]*>\{|\}", "", note or "").split("\n") if ln.strip()]
    if not lines:
        return "", []
    base = lines[0] if not re.match(r"^(\d+[.)]|[-•*])\s", lines[0]) else ""
    mods = [re.sub(r"^(\d+[.)]|[-•*])\s*", "", ln) for ln in lines[1 if base else 0:]]
    return base, [m for m in mods if _words(m)]


def evaluate(item, build, level=None):
    """Вердикт для тосту: {verdict, title, lines[]}. verdict: good / ok / no / gem / unknown."""
    name = item.get("name") or item.get("base") or "Предмет"
    cls = (item.get("cls") or "").lower()
    lines = []
    if not build:
        return {"verdict": "unknown", "title": name, "lines": ["Немає білда для порівняння — встанови білд у «Білди»"]}
    if "gem" in cls:
        gname = re.sub(r"\bsupport\b", "", (item.get("name") or item.get("base") or "").lower())
        gname = re.sub(r"[^a-z ]", "", gname).split()
        for s in build.get("skills") or []:
            d = s if isinstance(s, dict) else {"id": s}
            sups = [x if isinstance(x, str) else x.get("id", "") for x in d.get("support_skills") or []]
            for gid, kind in [(d.get("id", ""), "скіл")] + [(x, "сапорт") for x in sups]:
                if gname and _gem_id_name(gid).replace("  ", " ").split() == gname:
                    a, b = _interval(d)
                    return {"verdict": "gem", "title": name,
                            "lines": [f"Є в білді ({kind}), рівні {a}–{b}" if b < 100 else f"Є в білді ({kind}), з {a} рівня"]}
        return {"verdict": "no", "title": name, "lines": ["Цього гема немає в білді"]}
    slots = _slots_for(cls)
    if not slots:
        return {"verdict": "unknown", "title": name, "lines": [f"Не знаю, у який слот: {item.get('cls')}"]}
    best = None
    for g in build.get("inventory_slots") or build.get("items") or []:
        if not isinstance(g, dict) or g.get("inventory_id") not in slots:
            continue
        a, b = _interval(g)
        if level and not (a <= level <= b) and best is not None:
            continue
        uniq = (g.get("unique_name") or "").strip()
        base, want = _desired(g.get("additional_text") or "")
        score = {"slot": g.get("inventory_id"), "uniq": uniq, "base": base, "want": want,
                 "range": (a, b)}
        if best is None or (level and a <= level <= b):
            best = score
    if best is None:
        return {"verdict": "no", "title": name, "lines": ["Білд не радить нічого для цього слота"]}
    slot = SLOT_UA.get(best["slot"], best["slot"])
    verdict = "ok"
    if best["uniq"]:
        if best["uniq"].lower() == (item.get("name") or "").lower():
            verdict = "good"
            lines.append(f"Рекомендує автор білда: {slot}")
        else:
            lines.append(f"Для «{slot}» автор радить унікальний «{best['uniq']}»")
            verdict = "no" if item.get("rarity", "").lower() != "unique" else "ok"
    if best["base"]:
        if _words(best["base"]) & _words(item.get("base") or ""):
            lines.append(f"База як у гайді ({best['base']})")
        else:
            lines.append(f"Гайд радить базу: {best['base']}")
    if best["want"]:
        have = [w for w in best["want"] if any(len(_words(w) & _words(m)) >= max(1, min(2, len(_words(w)))) for m in item["mods"])]
        lines.append(f"Бажані моди: {len(have)} з {len(best['want'])}" + (f" ({', '.join(h[:28] for h in have[:3])})" if have else ""))
        if not best["uniq"]:
            verdict = "good" if len(have) >= max(2, (len(best["want"]) + 1) // 2) else "ok" if have else "no"
    if item.get("req") and level and item["req"] > level:
        lines.append(f"Одягнеш з {item['req']} рівня (зараз {level})")
    if item.get("corrupted"):
        lines.append("Corrupted — змінити не можна")
    if not lines:
        lines.append(f"Слот: {slot}. Автор білда не дав порад до модів")
    return {"verdict": verdict, "title": name, "lines": lines, "slot": slot}
