#!/usr/bin/env python3
"""PoE2 Companion — ядро без залежностей від Decky (тестується окремо).

Лише читає й пише файли, які гра офіційно підтримує:
  * лут-фільтр  …/Documents/My Games/Path of Exile 2/Decky.filter  (NeverSink, MIT)
  * білди       …/Documents/My Games/Path of Exile 2/BuildPlanner/*.build
  * журнал      <гра>/logs/Client.txt (лише читання)
Жодної взаємодії з процесом гри, ін'єкцій чи автоматизації дій — правила GGG.
"""
import glob
import json
import os
import re
import ssl
import tempfile
import time
import urllib.parse
import urllib.request

APPID = "2694490"
UA = "PoE2-Companion-Decky/0.1 (+https://github.com/olliolliolli/poe2-companion)"
HOME = os.path.expanduser("~")
DATA = os.path.join(HOME, ".config", "poe2companion")
CACHE = os.path.join(HOME, ".cache", "poe2companion")

FILTER_REPO = "NeverSinkDev/NeverSink-Filter-for-PoE2"
FILTER_NAME = "Decky"                       # у грі: Options → Game → Item Filter → Decky
STRICTNESS = ["0-SOFT", "1-REGULAR", "2-SEMI-STRICT", "3-STRICT", "4-VERY-STRICT",
              "5-UBER-STRICT", "6-UBER-PLUS-STRICT"]
STYLES = ["DEFAULT", "DARKMODE", "AURA", "COBALT", "CUSTOMSOUNDS", "MYTHIC", "NEBULA",
          "SUNPRISM", "VAAL", "ZEN"]
MAX_FILTER = 8 << 20
MAX_BUILD = 4 << 20


def set_home(home):
    global HOME, DATA, CACHE
    HOME = home
    DATA = os.path.join(HOME, ".config", "poe2companion")
    CACHE = os.path.join(HOME, ".cache", "poe2companion")


# ------------------------------------------------------------------ утиліти

def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def atomic_write(path, data, mode=0o644):
    """Запис через тимчасовий файл у тій самій теці + os.replace (гра не побачить половину)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".p2c-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_json(path, obj):
    atomic_write(path, json.dumps(obj, ensure_ascii=False, indent=1))


def _ssl_ctx():
    """Python у Decky не має системних сертифікатів (OPENSSLDIR=/usr/lib/ssl, якої на SteamOS нема)."""
    for c in (os.environ.get("SSL_CERT_FILE"), "/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem",
              "/etc/pki/tls/certs/ca-bundle.crt"):
        if c and os.path.isfile(c):
            return ssl.create_default_context(cafile=c)
    try:
        import certifi                      # є в бандлі Decky
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        return ssl.create_default_context()


LOCAL = ("localhost", "127.0.0.1", "::1", "0.0.0.0")


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    """Перенаправлення лише на https — без пониження до http і без localhost-сервісів."""
    def redirect_request(self, req, fp, code, msg, hdrs, newurl):
        u = urllib.parse.urlparse(newurl)
        if u.scheme != "https" or (u.hostname or "") in LOCAL:
            raise RuntimeError("перенаправлення не на https — відхилено")
        return super().redirect_request(req, fp, code, msg, hdrs, newurl)


_OPENER = [None]


def http_get(url, limit=MAX_FILTER, timeout=20, accept=None):
    _https(url)
    if _OPENER[0] is None:
        _OPENER[0] = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_ctx()), _HttpsOnly())
    req = urllib.request.Request(url, headers={"User-Agent": UA, **({"Accept": accept} if accept else {})})
    with _OPENER[0].open(req, timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("файл завеликий")
    return data


def _https(url):
    u = urllib.parse.urlparse(url.strip())
    if u.scheme != "https" or not u.netloc or (u.hostname or "") in LOCAL:
        raise RuntimeError("потрібне посилання https://…")
    return u


# ------------------------------------------------------------------ де гра

def _libraries(steam=None):
    steam = steam or os.path.join(HOME, ".local", "share", "Steam")
    libs = [os.path.join(steam, "steamapps")]
    try:
        with open(os.path.join(steam, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="ignore") as f:
            for p in re.findall(r'"path"\s+"([^"]+)"', f.read()):
                s = os.path.join(p.replace("\\\\", "\\"), "steamapps")
                if s not in libs:
                    libs.append(s)
    except OSError:
        pass
    return libs


def locate(steam=None):
    """{install, compat, docs, client} — порожні рядки, якщо чогось немає."""
    out = {"install": "", "compat": "", "docs": "", "client": ""}
    libs = _libraries(steam)
    found = None
    for lib in libs:
        acf = os.path.join(lib, f"appmanifest_{APPID}.acf")
        if not os.path.isfile(acf):
            continue
        try:
            with open(acf, encoding="utf-8", errors="ignore") as f:
                m = re.search(r'"installdir"\s+"([^"]+)"', f.read())
        except OSError:
            m = None
        inst = os.path.join(lib, "common", m.group(1) if m else "Path of Exile 2")
        if os.path.isdir(inst):
            out["install"] = inst
            c = os.path.join(inst, "logs", "Client.txt")
            out["client"] = c if os.path.isfile(c) else ""
        found = lib
        break
    # префікс зазвичай поруч із грою, але Steam може тримати його на іншому диску
    for lib in ([found] if found else []) + [x for x in libs if x != found]:
        comp = os.path.join(lib, "compatdata", APPID)
        if os.path.isdir(os.path.join(comp, "pfx")):
            out["compat"] = comp
            out["docs"] = os.path.join(comp, "pfx", "drive_c", "users", "steamuser", "Documents",
                                       "My Games", "Path of Exile 2")
            break
    return out


# ------------------------------------------------------------------ лут-фільтри

def _gh_api(path):
    return json.loads(http_get(f"https://api.github.com/repos/{FILTER_REPO}/{path}", 2 << 20, timeout=8,
                               accept="application/vnd.github+json"))


def filter_latest():
    """Остання версія NeverSink (тег релізу). Кешуємо на 30 хв, щоб не впертися в ліміт GitHub."""
    cache = os.path.join(CACHE, "filter_latest.json")
    c = load_json(cache, {}) or {}
    now = time.time()
    if c.get("tag") and now - c.get("t", 0) < 1800:
        return c
    if now - c.get("fail_t", 0) < 300:            # нещодавно не вдалося — не чекаємо мережу щоразу
        if c.get("tag"):
            return c
        raise RuntimeError(c.get("error") or "GitHub недоступний")
    try:
        rel = _gh_api("releases/latest")
    except Exception as e:  # noqa: BLE001
        c.update(fail_t=int(now), error=str(e)[:200])
        save_json(cache, c)
        if c.get("tag"):
            return c
        raise
    c = {"tag": rel["tag_name"], "date": rel.get("published_at", ""), "t": int(now)}
    save_json(cache, c)
    return c


def filter_path(strictness, style):
    """Шлях файлу в репозиторії NeverSink."""
    if strictness not in STRICTNESS or style not in STYLES:
        raise RuntimeError("невідомий варіант фільтра")
    if style == "DEFAULT":
        return f"NeverSink's filter 2 - {strictness}.filter"
    return f"(STYLE) {style}/NeverSink's filter 2 - {strictness} ({style.lower()}) .filter"


def _valid_filter(data):
    head = data[:4096].decode("utf-8", "replace")
    return len(data) > 20000 and "NeverSink" in head and re.search(rb"^(Show|Hide)\b", data, re.M) is not None


def fetch_filter(strictness, style, tag=None):
    """Байти фільтра: з кешу (якщо є для цього тегу) або з GitHub. Працює й без мережі (з кешу)."""
    path = filter_path(strictness, style)
    last = None
    try:
        tag = tag or filter_latest()["tag"]
    except Exception as e:  # noqa: BLE001
        tag, last = None, e
    if tag:
        cf = os.path.join(CACHE, "filters", re.sub(r"[^\w.-]", "_", tag), re.sub(r"[^\w.-]", "_", path))
        if os.path.isfile(cf):
            with open(cf, "rb") as f:
                return f.read(), tag
        try:
            url = f"https://raw.githubusercontent.com/{FILTER_REPO}/{urllib.parse.quote(tag)}/" + \
                urllib.parse.quote(path)
            data = http_get(url)
            if not _valid_filter(data):
                raise RuntimeError("завантажений файл не схожий на фільтр NeverSink")
            atomic_write(cf, data)
            return data, tag
        except Exception as e:  # noqa: BLE001
            last = e
    # без мережі — найновіший кеш цього варіанта
    best = sorted(glob.glob(os.path.join(CACHE, "filters", "*", re.sub(r"[^\w.-]", "_", path))),
                  key=os.path.getmtime, reverse=True)
    if best:
        with open(best[0], "rb") as f:
            return f.read(), os.path.basename(os.path.dirname(best[0])) + " (офлайн)"
    raise RuntimeError(f"не вдалося завантажити фільтр ({last}), а збереженої копії немає")


def install_filter(strictness, style, docs=None):
    docs = docs or locate()["docs"]
    if not docs:
        raise RuntimeError("спершу один раз запусти PoE2 — гра створить свої теки")
    data, tag = fetch_filter(strictness, style)
    dest = os.path.join(docs, FILTER_NAME + ".filter")
    first = not os.path.isfile(dest)
    atomic_write(dest, data)
    st = {"tag": tag, "strictness": strictness, "style": style, "t": int(time.time()), "path": dest}
    save_json(os.path.join(DATA, "filter.json"), st)
    return {**st, "first": first}


def filter_status(docs=None):
    st = load_json(os.path.join(DATA, "filter.json"), {}) or {}
    docs = docs if docs is not None else locate()["docs"]
    dest = os.path.join(docs, FILTER_NAME + ".filter") if docs else ""
    st["installed"] = bool(dest and os.path.isfile(dest))
    try:
        st["latest"] = filter_latest()["tag"]
    except Exception:
        st["latest"] = None
    st["update"] = bool(st["installed"] and st.get("latest") and st.get("tag") and
                        not str(st["tag"]).startswith(st["latest"]))
    return st


# ------------------------------------------------------------------ білди (Build Planner)

def builds_dir(docs=None):
    docs = docs or locate()["docs"]
    return os.path.join(docs, "BuildPlanner") if docs else ""


def _safe_name(name):
    name = re.sub(r"[^\w \-.()\[\]+]", "", str(name), flags=re.U).strip(" .")[:80]
    return name or "build"


def _summary(path, data=None):
    """Коротко про білд: назва, клас, к-сть етапів — терпимо до невідомих полів."""
    if data is None:
        data = load_json(path, None)
    s = {"file": os.path.basename(path), "name": os.path.splitext(os.path.basename(path))[0]}
    if isinstance(data, dict):
        for k in ("name", "title", "buildName"):
            if isinstance(data.get(k), str) and data[k].strip():
                s["name"] = data[k].strip()[:100]
                break
        if isinstance(data.get("ascendancy"), str) and data["ascendancy"]:
            s["class"] = ascendancy_name(data["ascendancy"])
        for k in ("author", "creator"):
            if isinstance(data.get(k), str):
                s["author"] = data[k][:60]
    try:
        s["t"] = int(os.path.getmtime(path))
    except OSError:
        pass
    return s


ASCENDANCY = {   # id з таблиці Ascendancy → назва (невідомі показуємо як є)
    "Warrior1": "Titan", "Warrior2": "Warbringer", "Warrior3": "Smith of Kitava",
    "Ranger1": "Deadeye", "Ranger3": "Pathfinder", "Huntress1": "Amazon", "Huntress3": "Ritualist",
    "Mercenary1": "Tactician", "Mercenary2": "Witchhunter", "Mercenary3": "Gemling Legionnaire",
    "Monk2": "Invoker", "Monk3": "Acolyte of Chayula", "Sorceress1": "Stormweaver",
    "Sorceress2": "Chronomancer", "Witch1": "Infernalist", "Witch2": "Blood Mage", "Witch3": "Lich",
    "Druid1": "Oracle", "Druid2": "Shaman",
}


def ascendancy_name(a):
    return ASCENDANCY.get(a, a[:1].upper() + a[1:] if a else a)


def gem_name(gid):
    """Metadata/Items/Gems/SkillGemEarthquake → Earthquake; SupportGemFastForward → Fast Forward."""
    g = str(gid).rsplit("/", 1)[-1]
    g = re.sub(r"^(SkillGem|SupportGem|Support|SkillGem_)", "", g)
    g = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", g).replace("_", " ").strip()
    return g or str(gid)


MARKUP = re.compile(r"<[^<>{}]*>\{|\}")


def plain(text):
    """Прибрати розмітку <red>{…} з additional_text."""
    return MARKUP.sub("", str(text or "")).strip()


def _interval(x):
    li = x.get("level_interval") if isinstance(x, dict) else None
    if isinstance(li, (int, float)):
        return [int(li), 100]
    if isinstance(li, list) and li:
        a = int(li[0])
        return [a, int(li[1]) if len(li) > 1 else 100]
    return [1, 100]


def build_plan(data):
    """Перегляд білда в плагіні: геми з сапортами, етапи пасивок, підказки до спорядження."""
    skills = []
    for s in data.get("skills") or []:
        d = s if isinstance(s, dict) else {"id": s}
        sup = [gem_name(x if isinstance(x, str) else x.get("id", "")) for x in d.get("support_skills") or []]
        skills.append({"name": gem_name(d.get("id", "")), "lv": _interval(d), "supports": sup,
                       "note": plain(d.get("additional_text"))})
    stages = {}
    notes = []
    for p in data.get("passives") or []:
        d = p if isinstance(p, dict) else {"id": p}
        lv = tuple(_interval(d))
        stages[lv] = stages.get(lv, 0) + 1
        if d.get("additional_text"):
            notes.append({"lv": list(lv), "note": plain(d["additional_text"])[:200]})
    gear = []
    for g in data.get("inventory_slots") or data.get("items") or []:
        if isinstance(g, dict):
            gear.append({"slot": g.get("inventory_id", ""), "lv": _interval(g),
                         "unique": g.get("unique_name") or "", "note": plain(g.get("additional_text"))})
    return {"name": data.get("name") or "", "author": data.get("author") or "",
            "link": data.get("link") or "", "class": ascendancy_name(data.get("ascendancy") or ""),
            "description": plain(data.get("description"))[:2000],
            "skills": sorted(skills, key=lambda x: x["lv"][0]),
            "passive_stages": [{"lv": list(k), "count": v} for k, v in sorted(stages.items())],
            "passive_notes": notes[:40], "gear": gear,
            "passives_total": sum(stages.values())}


def downloads(home=None):
    """*.build у ~/Downloads — те, що користувач завантажив у браузері Steam чи на робочому столі."""
    d = os.path.join(home or HOME, "Downloads")
    out = []
    for p in glob.glob(os.path.join(d, "*.build")) + glob.glob(os.path.join(d, "*", "*.build")):
        s = _summary(p)
        s["path"] = p
        out.append(s)
    return sorted(out, key=lambda x: -x.get("t", 0))[:30]


def import_download(path, docs=None):
    d = os.path.realpath(os.path.join(HOME, "Downloads"))
    p = os.path.realpath(path)
    if not p.startswith(d + os.sep) or not p.endswith(".build") or not os.path.isfile(p):
        raise RuntimeError("файл не знайдено в Downloads")
    with open(p, "rb") as f:
        raw = f.read(MAX_BUILD + 1)
    return save_build(raw, os.path.splitext(os.path.basename(p))[0], docs)


def list_builds(docs=None):
    d = builds_dir(docs)
    if not d or not os.path.isdir(d):
        return []
    out = [_summary(p) for p in glob.glob(os.path.join(d, "*.build"))]
    return sorted(out, key=lambda x: -x.get("t", 0))


def save_build(raw, name=None, docs=None):
    """Зберегти .build (JSON). raw — bytes/str. Перевіряємо, що це справді JSON-об'єкт."""
    d = builds_dir(docs)
    if not d:
        raise RuntimeError("спершу один раз запусти PoE2 — гра створить свої теки")
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    if len(raw) > MAX_BUILD:
        raise RuntimeError("білд завеликий")
    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError("це не файл білда (.build — це JSON)")
    if not isinstance(data, dict):
        raise RuntimeError("це не файл білда")
    base = _safe_name(name or _summary("x.build", data)["name"])
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        data["name"] = base                      # name — обов'язкове поле Build Planner
        raw = json.dumps(data, ensure_ascii=False, indent=1)
    path = os.path.join(d, base + ".build")
    i = 2
    while os.path.exists(path):
        path = os.path.join(d, f"{base} ({i}).build")
        i += 1
    atomic_write(path, raw)
    return _summary(path, data)


def import_build_url(url, docs=None):
    u = _https(url)
    data = http_get(u.geturl(), MAX_BUILD, accept="application/json, */*")
    name = os.path.splitext(os.path.basename(urllib.parse.unquote(u.path)))[0] or None
    return save_build(data, name if name and name.lower() not in ("build", "export", "download") else None, docs)


def delete_build(file, docs=None):
    d = builds_dir(docs)
    if not d:
        raise RuntimeError("теки гри не знайдено")
    p = os.path.join(d, os.path.basename(file))
    if not file.endswith(".build") or not os.path.isfile(p):
        raise RuntimeError("білд не знайдено")
    os.remove(p)


def read_build(file, docs=None):
    d = builds_dir(docs)
    if not d:
        raise RuntimeError("теки гри не знайдено")
    p = os.path.join(d, os.path.basename(file))
    data = load_json(p, None)
    if data is None:
        raise RuntimeError("не вдалося прочитати білд")
    if not isinstance(data, dict):
        raise RuntimeError("не вдалося прочитати білд")
    return {"summary": _summary(p, data), "plan": build_plan(data)}


# ------------------------------------------------------------------ Client.txt

_P = r"\[[A-Z]+ Client \d+\] "       # префікс рядка — щоб текст чату не обдурив розбір
RE_ZONE = [re.compile(_P + r"\[SCENE\] Set Source \[(?P<zone>[^\]]+)\]"),
           re.compile(_P + r": You have entered (?P<zone>.+?)\.\s*$")]
RE_GEN = re.compile(_P + r'Generating level (?P<lvl>\d+) area "(?P<area>[^"]+)"')
RE_LEVEL = re.compile(_P + r": (?P<char>\S+) \((?P<cls>[^)]+)\) is now level (?P<lvl>\d+)")
RE_DEATH = re.compile(_P + r": (?P<char>\S+) has been slain\.")
RE_WHISPER = re.compile(_P + r"@From (?:<[^>]*> )?(?P<who>[^:]+): (?P<msg>.*)$")
IGNORE_ZONES = {"(null)", "(unknown)"}


def tail_lines(path, max_bytes=512 << 10):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - max_bytes))
            data = f.read()
    except OSError:
        return []
    lines = data.decode("utf-8", "replace").splitlines()
    return lines[1:] if size > max_bytes else lines


def parse_client(lines, char=None):
    """Стан з хвоста журналу: зона, рівень зони, персонаж, рівень, смерті, шепоти."""
    st = {"zone": None, "area_level": None, "char": None, "cls": None, "level": None,
          "deaths": 0, "whispers": [], "zone_since": None}
    for ln in lines:
        ts = ln[:19] if re.match(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d", ln) else None
        m = RE_GEN.search(ln)
        if m:
            st["area_level"] = int(m.group("lvl"))
            continue
        for rz in RE_ZONE:
            m = rz.search(ln)
            if m and m.group("zone") not in IGNORE_ZONES:
                if m.group("zone") != st["zone"]:
                    st["zone_since"] = ts
                st["zone"] = m.group("zone")
                break
        else:
            m = RE_LEVEL.search(ln)
            if m and (not char or m.group("char") == char):
                st.update(char=m.group("char").strip(), cls=m.group("cls"), level=int(m.group("lvl")))
                continue
            m = RE_DEATH.search(ln)
            if m and (not st["char"] or m.group("char").strip() == st["char"]):
                st["deaths"] += 1
                continue
            m = RE_WHISPER.search(ln)
            if m:
                st["whispers"] = (st["whispers"] + [{"t": ts, "who": m.group("who").strip(),
                                                      "msg": m.group("msg")[:200]}])[-10:]
    return st


# ------------------------------------------------------------------ ціни (poe.ninja)

NINJA = "https://poe.ninja/poe2/api"


def league():
    idx = json.loads(http_get(f"{NINJA}/data/index-state", 1 << 20, timeout=10))
    for lg in idx.get("economyLeagues", []):
        if not lg.get("hardcore") and lg.get("indexed"):
            return lg["name"]
    return "Standard"


KINDS = ("Currency",)


def prices(kind="Currency", lg=None):
    if kind not in KINDS:
        raise RuntimeError("невідомий розділ цін")
    cache = os.path.join(CACHE, f"prices_{kind}.json")
    c = load_json(cache, {}) or {}
    if c.get("lines") and time.time() - c.get("t", 0) < 900:
        return c
    lg = lg or league()
    d = json.loads(http_get(f"{NINJA}/economy/exchange/current/overview?league={urllib.parse.quote(lg)}"
                            f"&type={urllib.parse.quote(kind)}", 4 << 20))
    names = {i["id"]: i.get("name", i["id"]) for i in (d.get("items") or []) + ((d.get("core") or {}).get("items") or [])}
    core = d.get("core") or {}
    lines = []
    for ln in d.get("lines", []):
        v = ln.get("primaryValue")
        if v is None:
            continue
        lines.append({"id": ln["id"], "name": names.get(ln["id"], ln["id"]), "value": v,
                      "change": (ln.get("sparkline") or {}).get("totalChange"),
                      "volume": ln.get("volumePrimaryValue")})
    lines.sort(key=lambda x: -x["value"])
    c = {"league": lg, "primary": names.get(core.get("primary"), core.get("primary")),
         "rates": core.get("rates", {}), "lines": lines, "t": int(time.time())}
    save_json(cache, c)
    return c
