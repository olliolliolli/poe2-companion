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


def _stat_id(idx, mod, cat, kind="explicit"):
    key = _norm(mod)
    neg = False
    cands = idx.get(kind, {}).get(key)
    if not cands and "reduced" in key:
        cands, neg = idx.get(kind, {}).get(key.replace("reduced", "increased")), True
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
        return None
    if re.search(r"(?i)adds .* to ", mod) and len(nums) >= 2:
        return (nums[0] + nums[1]) / 2                  # «Adds 5 to 82» — ринок шукає за середнім
    return nums[0]


# ------------------------------------------------------------------ запит на ринок

RES = re.compile(r"(?i)^\+?\d+% to (fire|cold|lightning) resistance$")
RES2 = re.compile(r"(?i)^\+?\d+% to (fire|cold|lightning) and (fire|cold|lightning|chaos) resistances$")
ALLRES = re.compile(r"(?i)^\+?\d+% to all elemental resistances$")
CHAOS = re.compile(r"(?i)^\+?\d+% to chaos resistance$")
LIFE = re.compile(r"(?i)^\+?\d+ to maximum life$")


def _min(v, k):
    return int(v) if v <= 9 else math.floor(v * k)             # «+3 до рівня скілів» — не 2


def build_query(item, relax=0):
    """{query, sort} для trade API або None (не знаємо категорії / немає модів)."""
    cat = CATEGORY.get((item.get("cls") or "").lower())
    if not cat or item.get("unidentified"):
        return None, []
    idx = stats_index()
    mods = item.get("mods") or []
    mk = item.get("mod_kinds") or [""] * len(mods)
    life = ele = chaos = 0.0
    filters, used = [], []
    k_mul = 0.9 if not relax else 0.75
    for m0, kind in zip(mods, mk):
        if kind in SKIP_KINDS:
            continue
        m = BR.sub(r"\1", m0)
        v = _value(m)
        if LIFE.match(m) and v:
            life += v
        elif RES.match(m) and v:
            ele += v
        elif RES2.match(m) and v:
            h = RES2.match(m)
            ele += v
            if h.group(2).lower() == "chaos":
                chaos += v
            else:
                ele += v
        elif ALLRES.match(m) and v:
            ele += 3 * v
        elif CHAOS.match(m) and v:
            chaos += v
        else:
            sid, neg = _stat_id(idx, m, cat)
            if not sid or v is None or neg:
                continue
            filters.append({"id": sid, "value": {"min": _min(v, k_mul)}})
        used.append(m0)
    pseudo = []
    if life >= 30:
        pseudo.append({"id": "pseudo.pseudo_total_life", "value": {"min": math.floor(life * k_mul)}})
    if ele >= 20:
        pseudo.append({"id": "pseudo.pseudo_total_elemental_resistance", "value": {"min": math.floor(ele * k_mul)}})
    if chaos >= 10:
        pseudo.append({"id": "pseudo.pseudo_total_chaos_resistance", "value": {"min": math.floor(chaos * k_mul)}})
    if not pseudo and not filters:
        return None, []
    stats = []
    if pseudo:
        stats.append({"type": "and", "filters": pseudo})
    if filters:
        filters = filters[:8]
        need = len(filters) - (1 if len(filters) >= 3 else 0) - relax
        stats.append({"type": "count", "value": {"min": max(1, need)}, "filters": filters})
    rar = "magic" if (item.get("rarity") or "").lower() == "magic" else "rare"
    q = {"query": {"status": {"option": "securable"}, "stats": stats,
                   "filters": {"type_filters": {"filters": {"category": {"option": cat},
                                                            "rarity": {"option": rar}}},
                               "trade_filters": {"filters": {"collapse": {"option": "true"}}},
                               "misc_filters": {"filters": {"corrupted": {"option": "true" if item.get("corrupted") else "false"}}}}},
         "sort": {"price": "asc"}}
    return q, used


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
