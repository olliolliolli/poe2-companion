"""PoE2 Companion · небезпечні моди вейстоуна (мапи) для твого білда.

Список модів — poe2db.tw (Waystones Mods, 1.0). Поділ на «небезпечно для всіх» / «лише для певних білдів»
— наша оцінка за змістом моду (офіційного списку немає). Теги білда визначаємо евристично з .build.
"""
import re

# (шаблон regex, рівень: "deadly" | "build", теги білда, коротко українською)
RULES = [
    (r"maximum Player Resistances", "deadly", (), "менший макс. опір"),
    (r"Monster Damage Penetrates .* Elemental Resistances", "deadly", (), "пробиття опорів"),
    (r"Monsters fire \d+ additional Projectiles", "deadly", (), "додаткові снаряди монстрів"),
    (r"Monsters deal .* of Damage as Extra (Fire|Cold|Lightning|Chaos)", "deadly", (), "додатковий стихійний/хаос урон"),
    (r"increased Monster Damage", "deadly", (), "сильніший урон монстрів"),
    (r"Monsters have .* increased Attack, Cast and Movement Speed", "deadly", (), "швидші монстри"),
    (r"Monsters have .* increased Critical Hit Chance", "deadly", (), "криты монстрів"),
    (r"Monsters have 50% increased Area of Effect", "deadly", (), "більша площа атак"),
    (r"Rare Monsters have 1 additional Modifier", "deadly", (), "сильніші рарні монстри"),
    (r"Monsters have .* chance to Poison on Hit", "build", ("all",), "отрута"),
    (r"Monsters have .* chance to inflict Bleeding", "build", ("melee",), "кровотеча"),
    (r"Monsters Break Armour", "build", ("armour",), "ламають броню"),
    (r"Monsters have .* increased Accuracy Rating", "build", ("evasion",), "точність проти ухилення"),
    (r"Monsters have .* increased Stun Buildup", "build", ("es", "caster"), "легше оглушують"),
    (r"\+?\d+% Monster Elemental Resistances", "build", ("elemental",), "опір монстрів стихіям"),
    (r"Monsters are Armoured", "build", ("physical",), "броньовані монстри"),
    (r"Monsters are Evasive", "build", ("attack",), "ухильні монстри"),
    (r"Monsters gain .* maximum Life as Extra maximum Energy Shield", "build", ("dot", "ailment"), "щит монстрам"),
    (r"Monsters have .* increased Ailment Threshold", "build", ("ailment",), "поріг ailments"),
    (r"Cursed with Enfeeble", "build", ("all",), "прокляття Enfeeble"),
    (r"Cursed with Temporal Chains", "build", ("caster", "speed"), "прокляття Temporal Chains"),
    (r"Cursed with Elemental Weakness", "build", ("all",), "прокляття Elemental Weakness"),
    (r"patches of Ignited Ground", "build", ("melee",), "палаюча земля"),
    (r"patches of Chilled Ground", "build", ("melee",), "холодна земля"),
    (r"patches of Shocked Ground", "build", ("melee",), "шокова земля"),
    (r"reduced Flask Charges", "build", ("flask",), "менше зарядів фласок"),
    (r"less Recovery Rate of Life and Energy Shield", "build", ("regen", "es"), "гірше відновлення"),
    (r"less Cooldown Recovery Rate", "build", ("cooldown",), "довші кулдауни"),
    (r"reduced Extra Damage from Critical Hits", "build", ("crit",), "менше крит-урону по монстрах"),
    (r"less effect of Curses on Monsters", "build", ("curse",), "слабші твої прокльони"),
    (r"increased Elemental Ailment Application", "build", ("all",), "частіші ailments на тобі"),
    (r"more Monster Life", "build", ("dot", "lowdps"), "більше життя монстрів"),
]
PROPS = ("Revives Available", "Pack Size", "Rare Monsters", "Magic Monsters", "Waystone Drop Chance",
         "Item Rarity", "Monster Rarity", "Monster Effectiveness")


def build_tags(build):
    """Грубий профіль білда з .build: міньйони, крит, ailments, ES/ухилення/броня, ближній бій, касти."""
    if not build:
        return set()
    words = " ".join(str((s if isinstance(s, dict) else {"id": s}).get("id", "")) +
                     " " + " ".join(str(x if isinstance(x, str) else x.get("id", ""))
                                    for x in ((s if isinstance(s, dict) else {}).get("support_skills") or []))
                     for s in build.get("skills") or []).lower()
    gear = " ".join(str(g.get("additional_text") or "") for g in build.get("inventory_slots") or [] if isinstance(g, dict)).lower()
    tags = {"all", "flask"}
    if re.search(r"minion|skeleton|zombie|raise|summon|spectre", words):
        tags |= {"minion"}
    if re.search(r"crit", words + gear):
        tags |= {"crit"}
    if re.search(r"ignite|poison|bleed|wither|contagion|essence ?drain|incinerat", words):
        tags |= {"ailment", "dot"}
    if re.search(r"curse|hex|despair|enfeeble|vulnerab|flammab|conductiv|hypotherm", words):
        tags |= {"curse"}
    if "energy shield" in gear:
        tags |= {"es"}
    if "evasion" in gear:
        tags |= {"evasion"}
    if "armour" in gear:
        tags |= {"armour"}
    if re.search(r"spark|arc|fireball|frostbolt|comet|lightning|flame|ice ?nova|bolt|orb|storm|cast", words):
        tags |= {"caster", "elemental"}
    if re.search(r"cyclone|slam|strike|sweep|swing|cleave|charge|blade|sword|mace|axe|quarterstaff|whirl", words):
        tags |= {"melee", "attack", "physical"}
    if re.search(r"bow|crossbow|arrow|\bshot|spear|barrage|rainof|\brain\b", words):
        tags |= {"attack", "projectile"}
    if re.search(r"cooldown|totem|herald", words):
        tags |= {"cooldown"}
    return tags


def evaluate(item, build=None):
    if item.get("unidentified"):
        return {"verdict": "ok", "title": item.get("name") or item.get("base") or "Waystone",
                "lines": ["Не ідентифікований — моди невідомі. Ідентифікуй і натисни L4 ще раз"], "kind": "waystone"}
    mods = item.get("mods") or []
    tags = build_tags(build)
    deadly, for_build, other = [], [], []
    for m in mods:
        for pat, lvl, tg, ua in RULES:
            if re.search(pat, m, re.I):
                if lvl == "deadly":
                    deadly.append(ua)
                elif not build or set(tg) & tags:
                    for_build.append(ua)
                else:
                    other.append(ua)
                break
    props = item.get("props") or {}
    lines = []
    if deadly:
        lines.append("Небезпечно: " + ", ".join(dict.fromkeys(deadly)))
    if for_build:
        lines.append(("Для твого білда: " if build else "Залежить від білда: ") + ", ".join(dict.fromkeys(for_build)))
    if other:
        lines.append("Не страшно для білда: " + ", ".join(dict.fromkeys(other)))
    info = [f"{k.replace('Available', '').strip()}: {props[k]}" for k in ("Revives Available", "Pack Size", "Item Rarity",
                                                                          "Waystone Drop Chance") if props.get(k)]
    if info:
        lines.append(" · ".join(info))
    verdict = "no" if len(deadly) >= 2 or (deadly and for_build) else "ok" if deadly or for_build else "good"
    if not mods:
        verdict = "good"
        lines.insert(0, "Без модів — безпечно")
    return {"verdict": verdict, "title": item.get("name") or item.get("base") or "Waystone", "lines": lines,
            "kind": "waystone"}
