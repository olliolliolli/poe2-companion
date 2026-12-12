"""Порівняння предметів через Path of Building 2 без GUI (bin/pob/pobserver.lua під luajit).

PobServer — асинхронний клієнт: один процес luajit на час гри (start/stop), запити JSON-рядками з id.
Чисті функції без luajit (тестуються окремо): normalize_item (OCR-текст тултіпа → структура для сервера),
synth_payload (.build → команда synth), verdict (краще/гірше/рівноцінно), summary_lines (2–3 рядки для тосту).
"""
import asyncio
import hashlib
import json
import os
import re
import shutil
import time

import i18n
from i18n import t as _t

HERE = os.path.dirname(os.path.abspath(__file__))
POB_DIR = os.path.join(os.path.dirname(HERE), "bin", "pob")

READY_TIMEOUT = 20.0
REQUEST_TIMEOUT = 2.0
SYNTH_TIMEOUT = 15.0       # синтез і завантаження збірки — це повний перерахунок PoB, довше за порівняння
BACKOFF = (1, 2, 5, 10, 30, 60)

# ------------------------------------------------------------------ нормалізація OCR-тексту

SEP = re.compile(r"^[\s\-–—_=~.·]{3,}$")
RARITY_RE = re.compile(r"^rarity\s*[:;.]?\s*([a-z]+)", re.I)
ITEM_CLASS_RE = re.compile(r"^item\s*class\s*[:;]\s*(.+)$", re.I)
CLS_ILVL_RE = re.compile(r"^(?P<cls>[a-z][a-z' \-]*?)\s*[:;.]\s*item\s*level\s*[:;.]?\s*(?P<lvl>[0-9oOilI|]{1,3})\s*$", re.I)
ILVL_RE = re.compile(r"^item\s*level\s*[:;.]?\s*([0-9oOilI|]{1,3})\s*$", re.I)
PROP_RE = re.compile(r"^(?P<k>[a-z][a-z ()]*?)\s*[:;]\s*(?P<v>.+)$", re.I)
REQ_RE = re.compile(r"^requires?\b[:\s]*(?P<v>.*)$", re.I)
PROPS = {"quality", "armour", "armor", "evasion rating", "evasion", "energy shield", "spirit", "ward", "runic ward",
         "physical damage", "elemental damage", "fire damage", "cold damage", "lightning damage", "chaos damage",
         "critical hit chance", "critical strike chance", "attacks per second", "reload time", "block chance",
         "chance to block", "weapon range", "sockets", "level", "stack size", "charm slots", "limited to", "radius",
         "requirements", "str", "dex", "int", "strength", "dexterity", "intelligence", "item level", "charges",
         "lasts", "consumes", "currently has"}
FLAGS = {"corrupted", "unidentified", "mirrored", "sanctified", "twice corrupted"}
NOISE = re.compile(r"^(right click|shift click|place into|can be|travel to|unmodifiable|ctrl\s*\+|hold alt|"
                   r"double click|stack size|note:|~)", re.I)
RARITIES = {"normal": "Normal", "magic": "Magic", "rare": "Rare", "unique": "Unique", "relic": "Relic"}


def _ocr_int(s):
    s = re.sub(r"[oO]", "0", str(s))
    s = re.sub(r"[ilI|]", "1", s)
    m = re.search(r"\d+", s)
    return int(m.group(0)) if m else None


def clean_mod(line):
    """Рядок мода з OCR → нижній регістр для ModParser PoB; прибирає мітки тирів і PREFIX/SUFFIX, лагодить дужки."""
    s = str(line).strip()
    s = re.sub(r"[–—−‐]", "-", s)
    s = re.sub(r"(?<=\d)\s*[}\]]", ")", s)                     # 2(1-2} → 2(1-2)
    s = re.sub(r"[{\[]\s*(?=-?\d)", "(", s)
    s = re.sub(r"(?<=\d)[oO](?=[\d%)])", "0", s)               # 1O% → 10%
    s = re.sub(r"(?<=[\d(])[lI|](?=[\d%)\-])", "1", s)
    s = re.sub(r"(\d)\s*\(\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*\)", r"\1(\2-\3)", s)
    # мітки на початку: PREFIX/SUFFIX, T7, P1/S2, (T7), і T7, розпізнане як «17», перед числом
    for _ in range(3):
        s0 = s
        s = re.sub(r"^(?:prefix|suffix)\b[\s:\-]*", "", s, flags=re.I)
        s = re.sub(r"^[(\[]?[TtPpSs][0-9lI|]{1,2}[)\]]?\s+", "", s)
        s = re.sub(r"^\(?\d{1,2}\)?\s+(?=[+\-]?\d|\()", "", s)
        if s == s0:
            break
    s = re.sub(r"\s+\(?[Tt]\d{1,2}\)?$", "", s)
    s = re.sub(r"\s*\((?:augmented|unmet)\)", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower()


def _is_modish(s):
    return bool(re.match(r"^[+\-(]?\d", s)) or bool(re.match(r"^(adds|gain|grants|\d)", s, re.I))


def normalize_item(text):
    """OCR-текст тултіпа (PoB-подібний: Rarity, назва, ----, клас і рівень, властивості, моди) → dict
    {rarity, names, cls, ilvl, quality, sockets, props, req, implicits, mods, corrupted}."""
    lines = [re.sub(r"\s+", " ", x).strip() for x in str(text or "").replace("\r", "").split("\n")]
    out = {"rarity": None, "names": [], "cls": None, "ilvl": None, "quality": 0, "sockets": "",
           "props": {}, "req": {}, "implicits": [], "mods": [], "corrupted": False}
    i = 0
    while i < len(lines) and not lines[i]:
        i += 1
    # Item Class / Rarity у будь-якому порядку на початку
    for _ in range(2):
        if i < len(lines):
            m = ITEM_CLASS_RE.match(lines[i])
            if m:
                out["cls"] = m.group(1).strip()
                i += 1
                continue
            m = RARITY_RE.match(lines[i])
            if m:
                out["rarity"] = RARITIES.get(m.group(1).lower(), m.group(1).capitalize())
                i += 1
    # заголовок: до роздільника (або до першого рядка-властивості/мода), максимум 2 рядки
    while i < len(lines) and len(out["names"]) < 2:
        s = lines[i]
        if not s:
            i += 1
            continue
        if SEP.match(s) or CLS_ILVL_RE.match(s) or ILVL_RE.match(s) or _is_modish(s) or \
                (PROP_RE.match(s) and PROP_RE.match(s).group("k").lower() in PROPS):
            break
        out["names"].append(s)
        i += 1
    if not out["rarity"]:
        out["rarity"] = "Rare" if len(out["names"]) > 1 else "Magic"
    sections, cur = [], []
    for s in lines[i:]:
        if not s:
            continue
        if SEP.match(s):
            if cur:
                sections.append(cur)
            cur = []
            continue
        m = CLS_ILVL_RE.match(s)
        if m and "level" in s.lower():
            out["cls"] = out["cls"] or m.group("cls").strip()
            out["ilvl"] = _ocr_int(m.group("lvl"))
            continue
        m = ILVL_RE.match(s)
        if m:
            out["ilvl"] = _ocr_int(m.group(1))
            continue
        low = s.lower().strip(" .")
        if low in FLAGS:
            out["corrupted"] = out["corrupted"] or "corrupted" in low
            continue
        if NOISE.match(s):
            continue
        m = REQ_RE.match(s)
        if m and not _is_modish(s):
            v = m.group("v")
            lv = re.search(r"level\s*[:]?\s*([0-9oOilI|]+)", v, re.I)
            if lv:
                out["req"]["level"] = _ocr_int(lv.group(1))
            for n, a in re.findall(r"([0-9oOilI|]+)\s*(?:\(\w+\)\s*)?(str|dex|int)", v, re.I):
                out["req"][a.lower()] = _ocr_int(n)
            continue
        m = PROP_RE.match(s)
        if m and m.group("k").lower().strip() in PROPS and not _is_modish(s):
            k = m.group("k").lower().strip()
            v = re.sub(r"\s*\((?:augmented|unmet)\)", "", m.group("v"), flags=re.I).strip()
            if k == "quality":
                out["quality"] = _ocr_int(v) or 0
            elif k == "sockets":
                out["sockets"] = re.sub(r"[^Ss ]", "", v).upper().strip()
            elif k == "requirements":
                pass
            else:
                out["props"][k] = v
            continue
        cm = clean_mod(s)
        if cm:
            cur.append(cm)
    if cur:
        sections.append(cur)
    sections = [x for x in sections if x]
    if len(sections) >= 2:
        out["implicits"] = sections[0]
        out["mods"] = [x for sec in sections[1:] for x in sec]
    elif sections:
        out["mods"] = sections[0]
    return out


# ------------------------------------------------------------------ .build → synth

CLASS_NAMES = ("Warrior", "Ranger", "Huntress", "Mercenary", "Monk", "Sorceress", "Witch", "Druid", "Duelist",
               "Shadow", "Templar", "Marauder")


def _interval(x):
    li = x.get("level_interval") if isinstance(x, dict) else None
    if isinstance(li, (int, float)):
        return int(li), 100
    if isinstance(li, list) and li:
        return int(li[0]), int(li[1]) if len(li) > 1 else 100
    return 1, 100


def _active(x, level):
    a, b = _interval(x)
    return a <= level


def synth_payload(build_json, level, cls=None, main_skill=None):
    """Команда synth із файлу BuildPlanner: пасивки й геми, доступні на цьому рівні (level_interval)."""
    d = build_json if isinstance(build_json, dict) else {}
    level = max(1, min(100, int(level or 1)))
    asc = str(d.get("ascendancy") or "")
    base = re.match(r"[A-Za-z]+", asc)
    klass = base.group(0).capitalize() if base else None
    if not klass and cls:
        c = str(cls).strip().capitalize()
        klass = c if c in CLASS_NAMES else None
    passives = []
    for p in d.get("passives") or []:
        x = p if isinstance(p, dict) else {"id": p}
        if x.get("id") and _active(x, level):
            passives.append(str(x["id"]))
    skills = []
    for s in d.get("skills") or []:
        x = s if isinstance(s, dict) else {"id": s}
        gid = str(x.get("id") or "")
        if not gid or "PlayerDefault" in gid.rsplit("/", 1)[-1] or not _active(x, level):
            continue
        sup = [str(y.get("id") if isinstance(y, dict) else y) for y in x.get("support_skills") or []]
        skills.append({"id": gid, "supports": [y for y in sup if y and y != "None"]})
    # головне вміння: явно від користувача; інакше сервер сам вибере групу з найбільшим DPS
    return {"cmd": "synth", "class": klass, "ascendancy": asc or None, "level": level,
            "passives": passives, "skills": skills, "mainSkill": main_skill or None}


# ------------------------------------------------------------------ вердикт і підсумок

BETTER_PCT = 2.0
DROP_PCT = 2.0


def hard_flags(res):
    """Жорсткі прапорці: рез нижче капу, бракує вимог, від'ємний вільний Spirit."""
    out = []
    if res.get("capsLost"):
        out.append("caps")
    if res.get("reqMissing"):
        out.append("req")
    new, base = res.get("new") or {}, res.get("base") or {}
    sp = new.get("SpiritUnreserved")
    if isinstance(sp, (int, float)) and sp < 0 and sp < (base.get("SpiritUnreserved") or 0):
        out.append("spirit")
    return out


def verdict(res):
    """better / worse / sidegrade / unknown. Вага DPS і EHP однакова (рішення користувача)."""
    if not isinstance(res, dict) or res.get("error") or not isinstance(res.get("delta"), dict):
        return "unknown"
    d = res["delta"]
    dps = float(d.get("CombinedDPS%") or 0)
    ehp = float(d.get("TotalEHP%") or 0)
    ms = float(d.get("MovementSpeed") or 0)
    if hard_flags(res):
        return "worse"
    if (dps >= BETTER_PCT or ehp >= BETTER_PCT) and dps >= -DROP_PCT and ehp >= -DROP_PCT:
        return "better"
    if dps <= 0 and ehp <= 0 and ms <= 0:
        return "worse"
    return "sidegrade"


def _slot_name(slot):
    s = str(slot or "")
    base = re.sub(r" Swap$| Set \d$", "", s)
    names = {"Weapon 1": _t("зброя"), "Weapon 2": _t("друга рука"), "Helmet": _t("шолом"),
             "Body Armour": _t("броня"), "Gloves": _t("рукавиці"), "Boots": _t("чоботи"), "Amulet": _t("амулет"),
             "Ring 1": _t("кільце 1"), "Ring 2": _t("кільце 2"), "Ring 3": _t("кільце 3"), "Belt": _t("пояс"),
             "Flask 1": _t("фласка"), "Flask 2": _t("фласка"), "Charm 1": _t("чарм"), "Charm 2": _t("чарм"),
             "Charm 3": _t("чарм")}
    return names.get(base, s)


def _num(x, digits=1, sign=True):
    """+4,8 українською, +4.8 англійською; мінус — справжній «−»."""
    v = round(float(x), digits)
    if digits and v == int(v) and abs(v) >= 10:
        digits = 0
    s = f"{abs(v):.{digits}f}" if digits else f"{abs(int(round(v)))}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    if i18n.LANG == "uk":
        s = s.replace(".", ",")
    pre = "−" if v < 0 else ("+" if sign else "")
    return pre + s


ELEM = {"Fire": "Fire", "Cold": "Cold", "Lightning": "Lightning", "Chaos": "Chaos"}


def summary_lines(result, lang=None):
    """2–3 короткі рядки: вердикт зі слотом і головними змінами; рези/вимоги; нерозпізнані рядки."""
    if lang is not None and lang != i18n.LANG:
        saved = i18n.LANG
        i18n.LANG = "uk" if str(lang).lower().startswith("uk") else "en"
        try:
            return summary_lines(result, None)
        finally:
            i18n.LANG = saved
    res = result if isinstance(result, dict) else {}
    err = res.get("error")
    if err:
        msg = {"unknown_base": _t("Не впізнав базу предмета"), "no_slot": _t("Предмет не підходить у жоден слот"),
               "no_build": _t("Немає збірки для порівняння"), "pob_unavailable": _t("PoB не запущено"),
               "timeout": _t("PoB не відповів вчасно")}.get(err, _t("Помилка PoB: {e}", e=err))
        return [msg]
    v = res.get("verdict") or verdict(res)
    head = {"better": _t("✓ Краще"), "worse": _t("✗ Гірше"), "sidegrade": _t("≈ Рівноцінно")}.get(v, _t("? Невідомо"))
    d = res.get("delta") or {}
    parts = []
    dps, ehp = float(d.get("CombinedDPS%") or 0), float(d.get("TotalEHP%") or 0)
    if abs(dps) >= 0.1:
        parts.append(f"{_num(dps)}% DPS")
    if abs(ehp) >= 0.1:
        parts.append(f"{_num(ehp)}% EHP")
    for k, label in (("Life", "Life"), ("EnergyShield", "ES"), ("Spirit", "Spirit"), ("Mana", "Mana"),
                     ("MovementSpeed", _t("швидкість"))):
        x = float(d.get(k) or 0)
        if abs(x) >= (0.5 if k == "MovementSpeed" else 1) and len(parts) < 4:
            parts.append(f"{_num(x, 1 if k == 'MovementSpeed' else 0)}{'%' if k == 'MovementSpeed' else ''} {label}")
    if not parts:
        parts.append(_t("без змін"))
    first = f"{head} ({_slot_name(res.get('slot'))}): " + " · ".join(parts[:3])
    lines = [first]
    second = []
    caps = res.get("capsLost") or []
    if caps:
        second.append(_t("Рези нижче капу: {list}", list=", ".join(ELEM.get(c, c) for c in caps)))
    else:
        moved = []
        for e in ("Fire", "Cold", "Lightning", "Chaos"):
            x = float(d.get(e + "Resist") or 0)
            if abs(x) >= 1:
                moved.append(f"{e} {_num(x, 0)}%")
        base = res.get("base") or {}
        capped = all((base.get("Missing%sResist" % e) or 0) <= 0 for e in ("Fire", "Cold", "Lightning"))
        if capped and base:
            second.append(_t("Рези: кап тримається"))
        elif moved:
            second.append(_t("Рези: {list}", list=", ".join(moved[:3])))
    for r in res.get("reqMissing") or []:
        second.append(f"{r.get('attr')} −{int(r.get('need') or 0)}")
    if "spirit" in hard_flags(res):
        second.append(_t("Spirit: бракує {n}", n=int(-(res.get("new") or {}).get("SpiritUnreserved", 0))))
    if second:
        lines.append(" · ".join(second))
    unp = res.get("unparsed") or []
    if unp:
        lines.append(_t("Не розпізнано рядків: {n}", n=len(unp)))
    return lines[:3]


# ------------------------------------------------------------------ клієнт сервера

def _clean_env():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
    env.pop("CI", None)
    env.setdefault("PATH", "/usr/bin:/bin")
    return env


class PobServer:
    """Процес luajit pobserver.lua. Запити — з одного циклу asyncio бекенду Decky."""

    def __init__(self, pob_dir=None, luajit=None, log=None):
        self.dir = pob_dir or POB_DIR
        self.luajit = luajit
        self.log = log or (lambda msg: None)
        self.proc = None
        self.ready = False
        self.info = {}
        self._id = 0
        self._pending = {}
        self._reader = None
        self._errtail = []
        self._want = False
        self._starting = None
        self._fails = 0
        self._started_at = 0.0
        self._restart_task = None
        self._build_key = None
        self._build_req = None
        self.last_synth = None

    # ---- життєвий цикл
    def available(self):
        exe = self.luajit or shutil.which("luajit") or ("/usr/bin/luajit" if os.path.exists("/usr/bin/luajit") else None)
        return bool(exe) and os.path.isfile(os.path.join(self.dir, "pobserver.lua")) \
            and os.path.isdir(os.path.join(self.dir, "src"))

    async def start(self):
        self._want = True
        if self.ready and self.proc and self.proc.returncode is None:
            return True
        if self._starting:
            return await self._starting
        self._starting = asyncio.ensure_future(self._spawn())
        try:
            return await self._starting
        finally:
            self._starting = None

    async def stop(self):
        self._want = False
        if self._restart_task:
            self._restart_task.cancel()
            self._restart_task = None
        await self._kill()
        self._build_key = self._build_req = None

    async def _spawn(self):
        exe = self.luajit or shutil.which("luajit") or "/usr/bin/luajit"
        if not self.available():
            self.log("pob: немає luajit або bin/pob")
            return False
        t0 = time.monotonic()
        try:
            self.proc = await asyncio.create_subprocess_exec(
                exe, os.path.join("..", "pobserver.lua"), cwd=os.path.join(self.dir, "src"), env=_clean_env(),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                limit=8 << 20)
        except OSError as e:
            self.log(f"pob: не запустився: {e}")
            self._schedule_restart()
            return False
        asyncio.ensure_future(self._drain_err(self.proc))
        try:
            while True:
                line = await asyncio.wait_for(self.proc.stdout.readline(), READY_TIMEOUT - (time.monotonic() - t0))
                if not line:
                    raise EOFError("pob закрився під час старту")
                s = line.decode("utf-8", "replace").strip()
                if not s.startswith("{"):
                    continue
                msg = json.loads(s)
                if "ready" in msg:
                    if not msg["ready"]:
                        raise RuntimeError(msg.get("error") or "pob не стартував")
                    self.info = msg
                    break
        except (asyncio.TimeoutError, EOFError, RuntimeError, ValueError) as e:
            self.log(f"pob: старт невдалий: {e!r}; stderr: {' | '.join(self._errtail[-5:])}")
            await self._kill()
            self._schedule_restart()
            return False
        self.ready = True
        self._started_at = time.monotonic()
        self.info["startup_s"] = round(time.monotonic() - t0, 2)
        self._reader = asyncio.ensure_future(self._read(self.proc))
        self.log(f"pob: готовий за {self.info['startup_s']} с")
        if self._build_req:      # після перезапуску відновлюємо збірку
            try:
                await self.request(dict(self._build_req), timeout=SYNTH_TIMEOUT)
            except Exception as e:  # noqa: BLE001 — відновлення не критичне
                self.log(f"pob: не відновив збірку: {e!r}")
        return True

    async def _drain_err(self, proc):
        try:
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                self._errtail.append(line.decode("utf-8", "replace").rstrip()[:300])
                del self._errtail[:-50]
        except Exception:  # noqa: BLE001
            pass

    async def _read(self, proc):
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                s = line.decode("utf-8", "replace").strip()
                if not s.startswith("{"):
                    continue
                try:
                    msg = json.loads(s)
                except ValueError:
                    continue
                fut = self._pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    fut.set_result(msg)
        except Exception as e:  # noqa: BLE001
            self.log(f"pob: читання впало: {e!r}")
        if proc is self.proc:
            self.ready = False
            self._fail_pending("pob_unavailable")
            if self._want:
                self.log(f"pob: процес завершився ({proc.returncode}); stderr: {' | '.join(self._errtail[-5:])}")
                self._schedule_restart()

    def _fail_pending(self, err):
        for fut in self._pending.values():
            if not fut.done():
                fut.set_result({"error": err})
        self._pending.clear()

    async def _kill(self):
        proc, self.proc = self.proc, None
        self.ready = False
        self._fail_pending("pob_unavailable")
        if self._reader:
            self._reader.cancel()
            self._reader = None
        if proc and proc.returncode is None:
            try:
                proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass
            try:
                await asyncio.wait_for(proc.wait(), 1.0)
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), 2.0)
                except (ProcessLookupError, asyncio.TimeoutError):
                    pass

    def _schedule_restart(self):
        if not self._want or (self._restart_task and not self._restart_task.done()):
            return
        if self._started_at and time.monotonic() - self._started_at > 120:
            self._fails = 0      # довго пропрацював — пауза знову з початку
        delay = BACKOFF[min(self._fails, len(BACKOFF) - 1)]
        self._fails += 1

        async def later():
            await asyncio.sleep(delay)
            self._restart_task = None
            if self._want:
                await self.start()
        self._restart_task = asyncio.ensure_future(later())

    # ---- запити
    async def request(self, req, timeout=REQUEST_TIMEOUT):
        if not self.ready or not self.proc or self.proc.returncode is not None:
            return {"error": "pob_unavailable"}
        self._id += 1
        rid = self._id
        req = dict(req, id=rid)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            self.proc.stdin.write((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
            await self.proc.stdin.drain()
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            self._pending.pop(rid, None)
            # завислий PoB (напр. нескінченний цикл) — перезапуск, інакше черга відповідей зсунеться
            self.log(f"pob: тайм-аут {req.get('cmd')} — перезапуск")
            await self._kill()
            self._schedule_restart()
            return {"error": "timeout"}
        except (BrokenPipeError, ConnectionResetError):
            self._pending.pop(rid, None)
            return {"error": "pob_unavailable"}

    async def ping(self):
        return await self.request({"cmd": "ping"})

    async def stats(self):
        return await self.request({"cmd": "stats"})

    async def load_xml(self, xml):
        r = await self.request({"cmd": "load", "xml": xml}, timeout=SYNTH_TIMEOUT)
        if not r.get("error"):
            self._build_key, self._build_req = ("xml", hashlib.sha1(xml.encode()).hexdigest()), {"cmd": "load", "xml": xml}
        return r

    async def ensure_build(self, build_json, level, cls, main_skill=None):
        """Синтез збірки з активного .build під рівень персонажа; повторно не синтезує, якщо файл, рівень і
        головне вміння ті самі. Повертає відповідь synth (стати, unknownPassives, unknownGems) або {cached: True}."""
        if not isinstance(build_json, dict):
            return {"error": "no_build"}
        payload = synth_payload(build_json, level, cls, main_skill)
        key = (hashlib.sha1(json.dumps(build_json, sort_keys=True).encode()).hexdigest(), payload["level"], payload["mainSkill"])
        if key == self._build_key and self.ready:
            return {"cached": True}
        if not self.ready:
            await self.start()
        t0 = time.monotonic()
        r = await self.request(payload, timeout=SYNTH_TIMEOUT)
        if not r.get("error"):
            self._build_key, self._build_req = key, payload
            r["synth_s"] = round(time.monotonic() - t0, 2)
            self.last_synth = r
        return r

    async def compare(self, item_text, equipped_text=None, slot=None):
        """Порівняти новий предмет із надітим. equipped_text — текст надітого (для зброї може бути список з двох —
        беремо перший). Повертає відповідь сервера + verdict + summary (рядки поточною мовою)."""
        if isinstance(equipped_text, (list, tuple)):
            equipped_text = next((x for x in equipped_text if x), None)
        if self._build_key is None:
            r = {"error": "no_build"}
        else:
            req = {"cmd": "compare", "item": normalize_item(item_text)}
            if equipped_text:
                req["equipped"] = normalize_item(equipped_text)
            if slot:
                req["slot"] = slot
            t0 = time.monotonic()
            r = await self.request(req)
            r["compare_s"] = round(time.monotonic() - t0, 3)
        r["verdict"] = verdict(r)
        r["summary"] = summary_lines(r)
        return r


def decode_pob_code(code):
    """Код PoB (base64url + zlib) → XML. Inflate у PoB без GUI — заглушка, тому розпаковуємо тут."""
    import base64
    import zlib
    s = re.sub(r"\s+", "", str(code or "")).replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return zlib.decompress(base64.b64decode(s)).decode("utf-8")
