"""PoE2 Companion · приблизна ціна предмета.

Рідкісні / магічні — пошук схожих на офіційному ринку (trade API pathofexile.com, як Exiled Exchange 2):
головні моди з −10 % від значень, «миттєвий викуп», ціна = 20–50-й перцентиль перших 10 пропозицій.
Унікальні, валюта, геми — poe.ninja (економіка, оновлюється ~щогодини, динаміка за 7 днів).

Ліміти trade API спільні для всієї домашньої мережі — тримаємо їх із запасом і не робимо більше
2 пошуків на одне натискання. Дані продавців (акаунти, персонажі) не зберігаємо й не логуємо.
"""
import hashlib
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

import poe2c as P
from i18n import t as _t

TRADE = "https://www.pathofexile.com/api/trade2"
NINJA = "https://poe.ninja/poe2/api/economy"
UA = "PoE2-Companion-Decky/0.6 (contact: github olliolliolli/poe2-companion)"

CATEGORY = {
    "body armours": "armour.chest", "helmets": "armour.helmet", "gloves": "armour.gloves", "boots": "armour.boots",
    "shields": "armour.shield", "bucklers": "armour.buckler", "foci": "armour.focus", "quivers": "armour.quiver",
    "amulets": "accessory.amulet", "rings": "accessory.ring", "belts": "accessory.belt", "jewels": "jewel",
    "life flasks": "flask.life", "mana flasks": "flask.mana", "charms": "flask.charm",
    "claws": "weapon.claw", "daggers": "weapon.dagger", "one hand swords": "weapon.onesword",
    "one hand axes": "weapon.oneaxe", "one hand maces": "weapon.onemace", "spears": "weapon.spear",
    "flails": "weapon.flail", "two hand swords": "weapon.twosword", "two hand axes": "weapon.twoaxe",
    "two hand maces": "weapon.twomace", "quarterstaves": "weapon.warstaff", "talismans": "weapon.talisman",
    "bows": "weapon.bow", "crossbows": "weapon.crossbow", "wands": "weapon.wand", "sceptres": "weapon.sceptre",
    "staves": "weapon.staff", "waystones": "map.waystone", "tablets": "map.tablet", "relics": "sanctum.relic",
}
UNIQUE_TYPE = {
    "armour": "UniqueArmours", "weapon": "UniqueWeapons", "accessory": "UniqueAccessories", "flask.life": "UniqueFlasks",
    "flask.mana": "UniqueFlasks", "flask.charm": "UniqueCharms", "jewel": "UniqueJewels", "sanctum": "UniqueSanctumRelics",
    "map.tablet": "UniqueTablets",
}
EXCHANGE_TYPES = ("Currency", "Fragments", "Essences", "Runes", "SoulCores", "Ritual", "Expedition", "Delirium",
                  "Breach", "Abyss", "UncutGems", "LineageSupportGems", "Idols")
LOCAL_CATS = ("armour.", "weapon.")
SKIP_KINDS = ("rune", "enchant", "implicit")
MIN_GAP = {"search": 5.0, "fetch": 2.0}          # власний мінімум між запитами, с


# ------------------------------------------------------------------ HTTP з лімітами

def _cache(name):
    return os.path.join(P.CACHE, name)


class RateLimited(Exception):
    def __init__(self, wait):
        super().__init__(_t("ліміт ринку — ще {n} с", n=int(wait)))
        self.wait = int(wait)


def _limits():
    return P.load_json(_cache("trade_limits.json"), {}) or {}


def _save_limits(st):
    P.save_json(_cache("trade_limits.json"), st)


def _gate(kind):
    st, now = _limits(), time.time()
    until = min(float((st.get("blocked") or {}).get(kind, 0)), now + 7200)
    if until > now:
        raise RateLimited(until - now)
    last = float((st.get("last") or {}).get(kind, 0))
    gap = MIN_GAP[kind] - (now - last) if last <= now else 0
    if gap > 0:
        time.sleep(min(gap, MIN_GAP[kind]))


def _note(kind, headers):
    """Розібрати X-Rate-Limit-Ip / -State; блокуватися заздалегідь, із запасом в 1 звернення."""
    st = _limits()
    st.setdefault("last", {})[kind] = time.time()
    rules = (headers.get("X-Rate-Limit-Ip") or "").split(",")
    state = (headers.get("X-Rate-Limit-Ip-State") or "").split(",")
    until = float((st.get("blocked") or {}).get(kind, 0))
    for r, c in zip(rules, state):
        try:
            hits, period, _restrict = (int(x) for x in r.split(":"))
            cur, _p, active = (int(x) for x in c.split(":"))
        except ValueError:
            continue
        if active > 0:
            until = max(until, time.time() + active)
        elif cur >= hits - 1:
            until = max(until, time.time() + period)
    st.setdefault("blocked", {})[kind] = until
    _save_limits(st)


def _opener():
    if P._OPENER[0] is None:
        P._OPENER[0] = urllib.request.build_opener(urllib.request.HTTPSHandler(context=P._ssl_ctx()), P._HttpsOnly())
    return P._OPENER[0]


def _req(url, body=None, kind=None, limit=4 << 20, timeout=10):
    P._https(url)
    if kind:
        _gate(kind)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET",
                                 headers={"User-Agent": UA, "Accept": "application/json",
                                          **({"Content-Type": "application/json"} if data else {})})
    try:
        with _opener().open(req, timeout=timeout) as r:
            raw = r.read(limit + 1)
            if kind:
                _note(kind, r.headers)
    except urllib.error.HTTPError as e:
        if kind:
            _note(kind, e.headers)
        if e.code == 429:
            wait = int(e.headers.get("Retry-After") or 60)
            st = _limits()
            b = st.setdefault("blocked", {})
            b[kind or "search"] = max(float(b.get(kind or "search", 0)), time.time() + wait)
            _save_limits(st)
            raise RateLimited(wait)
        raise RuntimeError(_t("{host} відповів {code}", host=urllib.parse.urlparse(url).hostname, code=e.code))
    if len(raw) > limit:
        raise RuntimeError(_t("завелика відповідь"))
    try:
        return json.loads(raw)
    except ValueError:
        raise RuntimeError(_t("{host} повернув не JSON — можливо, Cloudflare; спробуй пізніше", host=urllib.parse.urlparse(url).hostname)) from None


# ------------------------------------------------------------------ довідник модів

BR = re.compile(r"\[(?:[^\]|]*\|)?([^\]]*)\]")


def _norm(text):
    t = BR.sub(r"\1", text)                                       # [Armour], [Resistances|Fire Resistance]
    t = re.sub(r"[+-]?\d+(?:\.\d+)?", "#", t).replace("+#", "#")
    return re.sub(r"\s+", " ", t).strip().lower()


def stats_index():
    path = _cache("trade_stats.json")
    c = P.load_json(path, None)
    if not c or time.time() - c.get("t", 0) > 86400:
        try:
            d = _req(f"{TRADE}/data/stats", limit=4 << 20, timeout=20)
            idx = {}
            for g in d.get("result", []):
                if g.get("id") not in ("explicit", "pseudo"):
                    continue
                for e in g.get("entries", []):
                    txt = e.get("text") or ""
                    local = txt.endswith("(Local)")
                    key = _norm(txt.replace(" (Local)", ""))
                    idx.setdefault(g["id"], {}).setdefault(key, []).append([e["id"], local])
            c = {"t": int(time.time()), "idx": idx}
            P.save_json(path, c)
        except Exception:  # noqa: BLE001 — старий довідник краще, ніж жодного
            if not c:
                raise
    return c["idx"]


def _loose(key):
    """Ключ без однини/множини й «an additional»: предмет пише «Loads 2 additional bolts», «Has 2 Charm Slots»,
    а довідник ринку — «Loads an additional bolt», «Has # Charm Slot» (у EE2 це кілька matchers на стат)."""
    k = re.sub(r"\ban additional\b", "# additional", key.replace(" (global)", ""))
    return re.sub(r"\b([a-z]{3,})s\b", r"\1", k)


_LOOSE = {}


def _loose_index(idx, kind):
    key = (id(idx), kind)
    if key not in _LOOSE:
        li = {}
        for k, v in idx.get(kind, {}).items():
            li.setdefault(_loose(k), []).extend(v)
        _LOOSE.clear()                                            # лише для поточного довідника
        _LOOSE[key] = li
    return _LOOSE[key]


def _stat_id(idx, mod, cat, kind="explicit"):
    key = _norm(mod)
    neg = False
    cands = idx.get(kind, {}).get(key)
    if not cands and "reduced" in key:
        cands, neg = idx.get(kind, {}).get(key.replace("reduced", "increased")), True
    if not cands:
        cands, neg = _loose_index(idx, kind).get(_loose(key)), False
    if not cands:
        return None, False
    if cat.startswith(LOCAL_CATS):
        loc = [c for c in cands if c[1]]
        if loc:
            return loc[0][0], neg
    glob = [c for c in cands if not c[1]]
    return (glob or cands)[0][0], neg


def _value(mod):
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", mod)]
    if not nums:
        return 1.0 if re.search(r"(?i)\ban additional\b", mod) else None   # «fire an additional Arrow» = 1
    if re.search(r"(?i)adds .* to ", mod) and len(nums) >= 2:
        return (nums[0] + nums[1]) / 2                  # «Adds 5 to 82» — ринок шукає за середнім
    return nums[0]


# ------------------------------------------------------------------ запит на ринок

# Звірено з Kvan7/Exiled-Exchange-2 (MIT): renderer/src/web/price-check/filters/{create-stat-filters,util}.ts,
# pseudo/index.ts. Звідти — ідеї (код написано заново): псевдо-суми з усіх джерел, крім рун (і з імпліцитів);
# гібридні резисти й атрибути розкладаються на складові; мінімум = значення −10 %, але не нижче нижньої межі
# ролу N(a-b); моди низьких тирів не вимагаємо (у EE2 за замовчуванням увімкнені лише Tier ≤ 2).
RES = re.compile(r"(?i)^\+?(\d+(?:\.\d+)?)% to (all elemental|fire|cold|lightning|chaos)"
                 r"(?: and (fire|cold|lightning|chaos))? resistances?$")
ATTR = re.compile(r"(?i)^\+?(\d+) to (strength|dexterity|intelligence)(?: and (strength|dexterity|intelligence))?$")
LIFE = re.compile(r"(?i)^\+?(\d+) to maximum life$")
PSEUDO_SKIP = ("rune",)                  # руну перебивають за копійки — у ціну предмета не рахуємо
LOW_TIER = 4                             # тир 5+ (1 — найкращий) не вимагаємо, якщо є хоча б два кращі моди


def _min(v, k, lo=None):
    """Мінімум для пошуку: −(1−k) від значення; малі числа («+3 до рівня скілів») — точно; не нижче межі ролу lo."""
    m = int(v) if v <= 9 else math.floor(v * k)
    if lo is not None and m < lo <= v:
        m = int(lo) if float(lo).is_integer() else round(lo, 2)     # 3.11 для «+3.45(3.11-3.8)%», не 4 > значення
    return m


def _roll_lo(m, rng):
    """Нижня межа ролу для значення _value(m): «Adds a to b» — середнє нижніх меж."""
    if not rng:
        return None
    if re.search(r"(?i)adds .* to ", m) and len(rng) >= 2:
        return (rng[0][0] + rng[1][0]) / 2
    return rng[0][0]


def build_query(item, relax=0):
    """{query, sort} для trade API або None (не знаємо категорії / немає модів)."""
    cat = CATEGORY.get((item.get("cls") or "").lower())
    if not cat or item.get("unidentified"):
        return None, []
    idx = stats_index()
    mods = item.get("mods") or []
    mk = item.get("mod_kinds") or [""] * len(mods)
    rngs = item.get("ranges") or [None] * len(mods)
    tiers = item.get("tiers") or {}
    tot = {"life": 0.0, "ele": 0.0, "chaos": 0.0, "strength": 0.0, "dexterity": 0.0, "intelligence": 0.0}
    own = set()                          # суми, до яких є внесок не з імпліцита — лише для них ставимо фільтр
    cands, used_p, strong = [], [], 0
    k_mul = 0.9 if not relax else 0.75
    for m0, kind, rng in zip(mods, mk, rngs):
        if kind in PSEUDO_SKIP:
            continue
        m = BR.sub(r"\1", m0)
        v = _value(m)
        r, a, lf = RES.match(m), ATTR.match(m), LIFE.match(m)
        hit = []
        if lf:
            hit = [("life", v)]
        elif r:
            parts = [x.lower() for x in (r.group(2), r.group(3)) if x]
            for p in parts:
                if p == "all elemental":
                    hit.append(("ele", 3 * v))
                else:
                    hit.append(("chaos" if p == "chaos" else "ele", v))
        elif a:
            hit = [(x.lower(), v) for x in (a.group(2), a.group(3)) if x]
        if hit:
            for key, val in hit:
                tot[key] += val
                if kind not in SKIP_KINDS:
                    own.add(key)
            if kind not in SKIP_KINDS:
                used_p.append(m0)
                strong += tiers.get(m0) is not None and tiers[m0] <= LOW_TIER
            continue
        if kind in SKIP_KINDS:
            continue
        sid, neg = _stat_id(idx, m, cat)
        if not sid or v is None or neg:
            continue
        lo, tier = (_roll_lo(m, rng) if not relax else None), tiers.get(m0)
        same = next((c for c in cands if c["id"] == sid), None)
        if same:                         # два моди одного стату (41% і 103% increased Armour) — ринок порівнює суму
            same["v"] += v
            same["lo"] = same["lo"] + lo if same["lo"] is not None and lo is not None else None
            same["tier"] = min(x for x in (same["tier"], tier) if x is not None) if (same["tier"] or tier) else None
            same["m"].append(m0)
        else:
            cands.append({"m": [m0], "id": sid, "v": v, "lo": lo, "tier": tier})
    # EE2 за замовчуванням вимагає лише моди Tier ≤ 2; ми м'якше — відкидаємо тир 5+, коли є хоча б два кращі
    # (рахуються й моди, що пішли в псевдо-суми: життя, резисти, атрибути)
    strong += sum(1 for c in cands if c["tier"] is not None and c["tier"] <= LOW_TIER)
    if strong >= 2:
        cands = [c for c in cands if c["tier"] is None or c["tier"] <= LOW_TIER]
    pseudo, counted = [], []
    for key, pid, need in (("life", "pseudo_total_life", 30), ("ele", "pseudo_total_elemental_resistance", 20),
                           ("chaos", "pseudo_total_chaos_resistance", 10)):
        if key in own and tot[key] >= need:
            pseudo.append({"id": f"pseudo.{pid}", "value": {"min": math.floor(tot[key] * k_mul)}})
    for key in ("strength", "dexterity", "intelligence"):          # атрибути — серед «count», як звичайні моди
        if key in own and tot[key] >= 10:
            counted.append({"id": f"pseudo.pseudo_total_{key}", "value": {"min": _min(tot[key], k_mul)}})
    filters = (counted + [{"id": c["id"], "value": {"min": _min(c["v"], k_mul, c["lo"])}} for c in cands])[:8]
    if not pseudo and not filters:
        return None, []
    stats = []
    if pseudo:
        stats.append({"type": "and", "filters": pseudo})
    if filters:
        need = len(filters) - (1 if len(filters) >= 3 else 0) - relax
        stats.append({"type": "count", "value": {"min": max(1, need)}, "filters": filters})
    rar = "magic" if (item.get("rarity") or "").lower() == "magic" else "rare"
    q = {"query": {"status": {"option": "securable"}, "stats": stats,
                   "filters": {"type_filters": {"filters": {"category": {"option": cat},
                                                            "rarity": {"option": rar}}},
                               "trade_filters": {"filters": {"collapse": {"option": "true"}}},
                               "misc_filters": {"filters": {"corrupted": {"option": "true" if item.get("corrupted") else "false"}}}}},
         "sort": {"price": "asc"}}
    return q, used_p + [x for c in cands for x in c["m"]]


# ------------------------------------------------------------------ курси й ціни poe.ninja

def _ninja(path, ttl=3600):
    key = hashlib.sha1(path.encode()).hexdigest()[:16]
    cf = _cache(f"ninja_{key}.json")
    c = P.load_json(cf, None)
    if c and time.time() - c.get("t", 0) < ttl:
        return c["d"]
    try:
        d = _req(f"{NINJA}/{path}", limit=8 << 20, timeout=15)
    except Exception:  # noqa: BLE001
        if c:
            return c["d"]
        raise
    P.save_json(cf, {"t": int(time.time()), "d": d})
    return d


def _in_ex(d):
    """{id: ціна в exalted} з відповіді poe.ninja (core.primary буває divine або exalted)."""
    core = d.get("core") or {}
    rates = core.get("rates") or {}
    prim = core.get("primary") or "exalted"
    mul = 1.0 if prim == "exalted" else float(rates.get("exalted") or 0)
    return {ln["id"]: float(ln.get("primaryValue") or 0) * mul for ln in d.get("lines", []) if ln.get("id")}, mul


def ex_rates(league):
    d = _ninja(f"exchange/current/overview?league={urllib.parse.quote(league)}&type=Currency")
    m, mul = _in_ex(d)
    m["exalted"] = 1.0
    if "divine" not in m and mul and (d.get("core") or {}).get("primary") == "divine":
        m["divine"] = mul
    return m


def fmt_ex(lo, hi, rates):
    if hi < 0.1:
        return "<0.1 ex"
    div = rates.get("divine") or 0
    if div and lo >= div:
        return f"~{lo / div:.1f}–{hi / div:.1f} div" if hi / div - lo / div >= 0.1 else f"~{lo / div:.1f} div"
    f = (lambda x: f"{x:.0f}" if x >= 10 else f"{x:.1f}".rstrip("0").rstrip("."))
    return f"~{f(lo)}–{f(hi)} ex" if f(lo) != f(hi) else f"~{f(lo)} ex"


# ------------------------------------------------------------------ оцінка

def _pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return 0.0
    i = min(len(xs) - 1, max(0, int(round(p * (len(xs) - 1)))))
    return xs[i]


def price_rare(item, league):
    q, used = build_query(item)
    if not q:
        return {"ok": False, "text": _t("Не розпізнав моди — ціну не рахую")}
    try:
        rates = ex_rates(league)
    except Exception:  # noqa: BLE001 — без poe.ninja рахуємо лише exalted-ціни
        rates = {"exalted": 1.0}
    lg = urllib.parse.quote(league)
    res = _req(f"{TRADE}/search/poe2/{lg}", q, kind="search")
    if (res.get("total") or 0) < 5:
        q1, used1 = build_query(item, relax=1)        # мало схожих — пом'якшити (не більше 2 пошуків)
        if q1:
            try:
                r1 = _req(f"{TRADE}/search/poe2/{lg}", q1, kind="search")
                if (r1.get("total") or 0) > (res.get("total") or 0):
                    res, used = r1, used1
            except RateLimited:
                pass
    ids = (res or {}).get("result") or []
    url = f"https://www.pathofexile.com/trade2/search/poe2/{lg}/{res.get('id')}" if res and res.get("id") else ""
    if not ids:
        return {"ok": True, "text": _t("Схожих у продажу немає"), "detail": _t("Рідкісна комбінація — оцінюй сам на ринку"),
                "url": url, "total": 0}
    got = _req(f"{TRADE}/fetch/{','.join(ids[:10])}?query={res['id']}&realm=poe2", kind="fetch")
    vals = []
    for r in got.get("result") or []:
        pr = ((r or {}).get("listing") or {}).get("price") or {}
        ex = rates.get(str(pr.get("currency")))
        if ex and pr.get("amount"):
            vals.append(float(pr["amount"]) * ex)
    total = int(res.get("total") or len(ids))
    if not vals:
        return {"ok": True, "text": _t("Ціни у незнайомій валюті"), "url": url, "total": total}
    lo, hi = _pct(vals, 0.2), _pct(vals, 0.5)
    ex_value = lo
    detail = (_t("найдешевші схожі з миттєвим викупом · {total} у продажу", total=total) if len(vals) >= 3
              else _t("мало даних ({total} у продажу)", total=total))
    return {"ok": True, "text": _t("від {price}", price=fmt_ex(lo, hi, rates)), "detail": detail, "url": url, "total": total,
            "mods_used": len(used), "ex": round(ex_value, 2)}


def price_unique(item, league):
    cat = CATEGORY.get((item.get("cls") or "").lower(), "")
    typ = next((t for k, t in UNIQUE_TYPE.items() if cat.startswith(k)), None)
    if not typ:
        return {"ok": False, "text": _t("Не знаю, де шукати ціну цього уніка")}
    d = _ninja(f"stash/current/item/overview?league={urllib.parse.quote(league)}&type={typ}")
    core = d.get("core") or {}
    mul = 1.0 if (core.get("primary") or "exalted") == "exalted" else float((core.get("rates") or {}).get("exalted") or 0)
    if item.get("unidentified") or (item.get("name") or "") == (item.get("base") or ""):
        return {"ok": True, "text": _t("Ідентифікуй предмет"), "detail": _t("Унікальний без назви — ціну видно після ідентифікації")}
    name = (item.get("name") or "").lower()
    hits = [ln for ln in d.get("lines") or [] if str(ln.get("name") or "").lower() == name]
    same = [h for h in hits if bool(h.get("corrupted")) == bool(item.get("corrupted"))]
    hits = [h for h in (same or hits) if int(h.get("listingCount") or 0) >= 2] or (same or hits)
    if not hits:
        return {"ok": True, "text": _t("Немає на poe.ninja"), "detail": _t("Рідкісний унік або нова ліга")}
    vals = [float(h.get("primaryValue") or 0) * mul for h in hits]
    rates = ex_rates(league)
    h = max(hits, key=lambda x: int(x.get("listingCount") or 0))
    ch = (h.get("sparkLine") or {}).get("totalChange")
    detail = _t("{n} у продажу", n=int(h.get("listingCount") or 0)) +         (" · " + _t("{pct} за 7 дн.", pct=f"{ch:+.0f}%") if isinstance(ch, (int, float)) else "")
    return {"ok": True, "text": fmt_ex(min(vals), max(vals), rates), "detail": detail, "source": "poe.ninja",
            "ex": round(min(vals), 2)}


def price_stack(item, league, types=EXCHANGE_TYPES):
    name = (item.get("name") or item.get("base") or "").lower()
    rates = ex_rates(league)
    for typ in types:
        try:
            d = _ninja(f"exchange/current/overview?league={urllib.parse.quote(league)}&type={typ}")
        except urllib.error.URLError:
            break                                      # немає мережі — не чекати 12 таймаутів
        except Exception:  # noqa: BLE001
            continue
        names = {i["id"]: str(i.get("name") or "").lower() for i in (d.get("items") or []) + ((d.get("core") or {}).get("items") or [])}
        m, _mul = _in_ex(d)
        for iid, nm in names.items():
            if nm == name and iid in m:
                return {"ok": True, "text": fmt_ex(m[iid], m[iid], rates), "detail": _t("за штуку · poe.ninja"), "source": "poe.ninja",
                        "ex": round(m[iid], 3)}
    return {"ok": True, "text": _t("Немає на poe.ninja")}


def price_item(item, league):
    """Головний вхід: вибрати джерело за рідкістю предмета. Не кидає — повертає {ok, text, …}."""
    rarity = (item.get("rarity") or "").lower()
    try:
        if league.startswith("SSF") or " SSF" in league:
            return {"ok": False, "text": _t("SSF — торгівлі немає"), "quiet": True}
        if rarity in ("normal", ""):
            return {"ok": False, "text": _t("Звичайний предмет — ціни немає"), "quiet": True}
        if rarity == "unique":
            return price_unique(item, league)
        cls = (item.get("cls") or "").lower()
        if "gem" in cls and "uncut" not in cls:
            # звичайний Skill/Support Gem ринку не має (гравці ріжуть Uncut самі) — лише Lineage-сапорти,
            # тож один розділ poe.ninja замість усіх 13; не знайшли — мовчимо
            r = price_stack(item, league, ("LineageSupportGems",))
            return r if r.get("ex") else {"ok": False, "text": _t("Ціну для цього типу не рахую"), "quiet": True}
        if rarity in ("currency", "gem") or "gem" in cls:
            return price_stack(item, league)
        if rarity in ("rare", "magic"):
            return price_rare(item, league)
        return {"ok": False, "text": _t("Ціну для цього типу не рахую"), "quiet": True}
    except RateLimited as e:
        return {"ok": False, "text": _t("Ліміт ринку — ще {n} с", n=e.wait), "wait": e.wait}
    except urllib.error.URLError:
        return {"ok": False, "text": _t("Немає зв'язку з сервером цін")}
    except TimeoutError:
        return {"ok": False, "text": _t("Сервер цін не відповів")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "text": _t("Не вдалося: {err}", err=e)}
