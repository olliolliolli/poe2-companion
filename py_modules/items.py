"""PoE2 Companion · розбір тексту предмета (Ctrl+C у грі) і порівняння з порадами білда.

Точний «наскільки краще» рахує лише Path of Building — тут порівняння з тим, що радить автор білда:
рекомендований унікальний предмет, база, бажані моди, рівень, геми.
"""
import re

from i18n import t as _t

SEP = "--------"
NUM = re.compile(r"[+-]?\d+(?:\.\d+)?")
TAGS = re.compile(r"\s*\((implicit|rune|enchant|desecrated|fractured|crafted|augmented)\)\s*$", re.I)
# розширений текст (PoE2 1.0 копіює його і звичайним Ctrl+C):
#   { Prefix Modifier "Rotund" (Tier: 7) — Life }
#   +110(100-119) to maximum Life
BR = re.compile(r"\[(?:[^\]|]*\|)?([^\]]*)\]")          # [Armour], [Resistances|Fire Resistance]
ADV_HDR = re.compile(r'^\{\s*(?P<kind>[^"{}]*?Modifier)(?:\s+"(?P<name>[^"]*)")?(?:\s*\(Tier:\s*(?P<tier>\d+)\))?[^}]*\}$')
RANGE = re.compile(r"(\d+(?:\.\d+)?)\((?:-?\d+(?:\.\d+)?)-(?:-?\d+(?:\.\d+)?)\)")
RANGE_AB = re.compile(r"\d+(?:\.\d+)?\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")   # межі ролу; буває й 48(50-46)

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


def _slot_ua(inv_id):
    names = {"Weapon1": _t("зброя"), "Weapon2": _t("друга рука"), "Offhand1": _t("друга рука"),
             "Offhand2": _t("друга рука"), "Helm1": _t("шолом"), "BodyArmour1": _t("броня"),
             "Gloves1": _t("рукавиці"), "Boots1": _t("чоботи"), "Amulet1": _t("амулет"),
             "Ring1": _t("кільце"), "Ring2": _t("кільце"), "Belt1": _t("пояс"),
             "Flask1": _t("фласка"), "Charm1": _t("чарм")}
    return names.get(inv_id, inv_id)


STOP = {"to", "of", "the", "a", "an", "and", "your", "with", "for", "per", "increased", "reduced", "more",
        "less", "additional", "adds", "gain", "gains", "on", "in", "while", "by", "is", "are", "you"}


def parse_item(text):
    """{cls, rarity, name, base, ilvl, req, mods[], corrupted} з тексту Ctrl+C.
    Паралельно до mods: mod_kinds[] (implicit, rune, desecrated…), ranges[] (межі ролів [(lo, hi)] або None);
    tiers{мод: тир} — з розширеного тексту PoE2 1.0."""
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
        m = re.search(r"Requires:?.*?Level\D{0,3}(\d+)", joined) or \
            (re.search(r"^Level\D{0,3}(\d+)", joined) if lines[0].startswith("Requirements") else None)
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
        if lines == ["Fractured Item"]:
            it["fractured"] = True
            continue
        if re.match(r"^Unidentified\b", lines[0]):
            it["unidentified"] = True
            continue
        if any(ln.startswith(("Note:", "\"")) for ln in lines):
            continue
        tier, hkind = None, None
        for ln in lines:
            h = ADV_HDR.match(ln)
            if h:
                tier = int(h.group("tier")) if h.group("tier") else None
                hkind = next((w for w in (h.group("kind") or "").lower().split()
                              if w in ("implicit", "rune", "enchant", "desecrated", "fractured", "crafted")), "explicit")
                continue                          # заголовок моду — тир і тип для наступних рядків
            if ln.startswith("{"):
                tier, hkind = None, None
                continue
            rng = [(min(float(a), float(b)), max(float(a), float(b))) for a, b in RANGE_AB.findall(ln)]
            ln = BR.sub(r"\1", RANGE.sub(r"\1", ln).replace(" — Unscalable Value", ""))
            tag = TAGS.search(ln)
            clean = TAGS.sub("", ln)
            if tier is not None:
                it.setdefault("tiers", {})[clean] = tier
            pm = re.match(r"^([A-Z][A-Za-z ]+): (.+)$", ln)
            if pm and not ln.startswith("Grants Skill:"):
                it.setdefault("props", {})[pm.group(1)] = TAGS.sub("", pm.group(2))
                continue                         # властивість (Physical Damage: …, Pack Size: …), не мод
            if len(ln) < 120 and not ln.startswith("Place into") and not ln.startswith("Right click"):
                it["mods"].append(clean)
                it.setdefault("mod_kinds", []).append(tag.group(1).lower() if tag else (hkind or ""))
                it.setdefault("ranges", []).append(rng or None)     # межі ролів з розширеного тексту (для мінімумів)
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


ROMAN = {"two": "ii", "three": "iii", "four": "iv", "five": "v"}


def _gem_id_name(gid):
    g = str(gid).rsplit("/", 1)[-1]
    g = re.sub(r"^(SkillGem|SupportGem|Support)", "", g)
    g = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", g).replace("_", " ").strip().lower()
    return " ".join(ROMAN.get(w, w) for w in g.split())


def _base_ok(guide, item_base):
    gw = _words(guide)
    return bool(gw) and gw <= _words(item_base)       # усі слова бази з гайду є в базі предмета


def _pick(cands, item, level):
    """Найкращий запис слота: рекомендований унікальний > збіг бази > підходить за рівнем > перший."""
    nm = (item.get("name") or "").lower()

    def key(g):
        a, b = _interval(g)
        base, _ = _desired(g.get("additional_text") or "")
        return (bool(nm) and (g.get("unique_name") or "").lower() == nm,
                _base_ok(base, item.get("base") or ""),
                not level or a <= level <= b)
    return max(cands, key=key) if cands else None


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
    name = item.get("name") or item.get("base") or _t("Предмет")
    cls = (item.get("cls") or "").lower()
    lines = []
    if cls == "waystones":
        import waystones as WS
        return WS.evaluate(item, build)
    if not build:
        return {"verdict": "unknown", "title": name, "lines": [_t("Немає білда для порівняння — встанови білд у «Білди»")]}
    if "gem" in cls:
        raw = (item.get("name") or item.get("base") or "").lower()
        if "uncut" in cls or "uncut" in raw:
            return {"verdict": "unknown", "title": name, "lines": [_t("Неогранений гем — вибери в ньому скіл з білда")]}
        g = re.sub(r"[^a-z ]", "", re.sub(r"\bsupport\b", "", raw)).split()
        for s_ in build.get("skills") or []:
            d = s_ if isinstance(s_, dict) else {"id": s_}
            sups = [x if isinstance(x, str) else x.get("id", "") for x in d.get("support_skills") or []]
            for gid, kind in [(d.get("id", ""), _t("скіл"))] + [(x, _t("сапорт")) for x in sups]:
                ids = _gem_id_name(gid).split()
                if g and ids and (ids == g or ids[:len(g)] == g or g[:len(ids)] == ids):
                    a, b = _interval(d)
                    return {"verdict": "gem", "title": name,
                            "lines": [_t("Є в білді ({kind}), рівні {a}–{b}", kind=kind, a=a, b=b) if b < 100
                                      else _t("Є в білді ({kind}), з {a} рівня", kind=kind, a=a)]}
        return {"verdict": "unknown", "title": name, "lines": [_t("Не знайшов у білді (назви можуть відрізнятися)")]}
    slots = _slots_for(cls)
    if not slots:
        return {"verdict": "unknown", "title": name, "lines": [_t("Не знаю, у який слот: {cls}", cls=item.get("cls"))]}
    cands = [g for g in build.get("inventory_slots") or build.get("items") or []
             if isinstance(g, dict) and g.get("inventory_id") in slots]
    g = _pick(cands, item, level)
    if g is None:
        return {"verdict": "unknown", "title": name, "lines": [_t("Білд не має порад для цього слота")]}
    slot = _slot_ua(g.get("inventory_id"))
    uniq = (g.get("unique_name") or "").strip()
    base, want = _desired(g.get("additional_text") or "")
    verdict = "ok"
    if uniq:
        if uniq.lower() == (item.get("name") or "").lower():
            verdict = "good"
            lines.append(_t("Рекомендує автор білда: {slot}", slot=slot))
        else:
            lines.append(_t("Для «{slot}» автор радить унікальний «{uniq}»", slot=slot, uniq=uniq))
    if base:
        lines.append(_t("База як у гайді ({base})", base=base) if _base_ok(base, item.get("base") or "")
                     else _t("Гайд радить базу: {base}", base=base))
    if item.get("unidentified"):
        lines.append(_t("Не ідентифіковано — моди невідомі"))
    elif want:
        def hit(w):
            ww = _words(w)
            if not ww:
                return False
            return any(len(ww & _words(m)) >= min(2, len(ww)) for m in item["mods"])
        have = [w for w in want if hit(w)]
        lines.append(_t("Бажані моди: {n} з {total}", n=len(have), total=len(want)) +
                     (f" ({', '.join(h[:28] for h in have[:3])})" if have else ""))
        strong = [w for w in have if len(_words(w)) >= 2]
        if not uniq and len(strong) >= max(2, (len(want) + 1) // 2):
            verdict = "good"
    if item.get("req") and level and item["req"] > level:
        lines.append(_t("Одягнеш з {req} рівня (зараз {level})", req=item["req"], level=level))
    if item.get("corrupted"):
        lines.append(_t("Corrupted — змінити не можна"))
    if not lines:
        lines.append(_t("Слот: {slot}. Автор білда не дав порад до модів", slot=slot))
    return {"verdict": verdict, "title": name, "lines": lines, "slot": slot}


__all__ = ["parse_item", "evaluate"]
