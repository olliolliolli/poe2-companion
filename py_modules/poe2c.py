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
import shutil
import ssl
import tempfile
import threading
import time
import zipfile
import hashlib
import urllib.parse
import urllib.request

import i18n
from i18n import t as _t

APPID = "2694490"
UA = "PoE2-Companion-Decky/0.7 (+https://github.com/olliolliolli/poe2-companion)"
HOME = os.path.expanduser("~")
DATA = os.path.join(HOME, ".config", "poe2companion")
CACHE = os.path.join(HOME, ".cache", "poe2companion")

FILTER_REPO = "NeverSinkDev/NeverSink-Filter-for-PoE2"
FILTER_NAME = "Decky"                       # стара назва (до 0.4) — мігруємо на назву NeverSink
BAD_FN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')    # недопустимі в іменах файлів (Wine / Windows)
MAX_BUILD_NAME = 40                         # як у Mobalytics: задовгі назви білдів валять гру (Deadlock)
CONFIG_INI = "poe2_production_Config.ini"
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


def atomic_write(path, data, mode=None):
    """Запис через тимчасовий файл у тій самій теці + os.replace (гра не побачить половину)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".p2c-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        if mode is None:
            try:
                mode = os.stat(path).st_mode & 0o7777          # права наявного файлу (напр. «лише читання»)
            except OSError:
                mode = 0o644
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
            raise RuntimeError(_t("перенаправлення не на https — відхилено"))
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
        raise RuntimeError(_t("файл завеликий"))
    return data


REPO = "olliolliolli/poe2-companion"
RE_VTAG = re.compile(r"^v(\d+(?:\.\d+)*)-b(\d+)$")


def ver_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v or ""))[:3]) or (0,)


def latest_release():
    """Найсвіжіший версійний реліз плагіна (теги vX.Y.Z-bN): {version, build, url, sha256}."""
    data = json.loads(http_get(f"https://api.github.com/repos/{REPO}/releases?per_page=20", limit=4 << 20,
                               accept="application/vnd.github+json"))
    best = None
    for r in data if isinstance(data, list) else []:
        m = RE_VTAG.match(r.get("tag_name") or "")
        if not m or r.get("draft"):
            continue
        asset = next((a for a in r.get("assets") or [] if a.get("name") == "PoE2-Companion.zip"), None)
        if not asset:
            continue
        key = (ver_tuple(m.group(1)), int(m.group(2)))
        if best is None or key > best[0]:
            best = (key, m.group(1), int(m.group(2)), asset)
    if not best:
        raise RuntimeError(_t("релізів на GitHub не знайдено"))
    _k, version, build, asset = best
    url = asset.get("browser_download_url") or ""
    digest = str(asset.get("digest") or "")
    sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else hashlib.sha256(http_get(url, limit=32 << 20)).hexdigest()
    return {"version": version, "build": build, "url": url, "sha256": sha}


def _https(url):
    u = urllib.parse.urlparse(url.strip())
    if u.scheme != "https" or not u.netloc or (u.hostname or "") in LOCAL:
        raise RuntimeError(_t("потрібне посилання https://…"))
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
        raise RuntimeError(c.get("error") or _t("GitHub недоступний"))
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
        raise RuntimeError(_t("невідомий варіант фільтра"))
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
                raise RuntimeError(_t("завантажений файл не схожий на фільтр NeverSink"))
            atomic_write(cf, data)
            return data, tag
        except Exception as e:  # noqa: BLE001
            last = e
    # без мережі — найновіший кеш цього варіанта
    best = sorted(glob.glob(os.path.join(CACHE, "filters", "*", re.sub(r"[^\w.-]", "_", path))),
                  key=os.path.getmtime, reverse=True)
    if best:
        with open(best[0], "rb") as f:
            return f.read(), os.path.basename(os.path.dirname(best[0])) + " " + _t("(офлайн)")
    raise RuntimeError(_t("не вдалося завантажити фільтр ({last}), а збереженої копії немає", last=last))


def filter_suggestion(st, cur=None, selected=None):
    """Коли підняти строгість фільтра NeverSink плагіна: друга половина кампанії → 2, мапи (або 65+) → 3, 80+ → 4.
    Лише вгору від встановленої; None — нічого радити (гра не йде, фільтра плагіна нема, або вже строгіше).
    selected — item_filter з конфігу гри: гравець вибрав інший фільтр — не радимо. Рівень із минулої сесії
    (level_guess) — теж ні, поки не почались мапи: персонаж міг бути інший."""
    if not st or not st.get("running"):
        return None
    if st.get("level_guess") and not st.get("in_map"):
        return None
    cur = cur if cur is not None else (load_json(os.path.join(DATA, "filter.json"), {}) or {})
    cs = cur.get("strictness")
    if cs not in STRICTNESS:
        return None
    if selected and str(selected).lower() != (str(cur.get("name") or "") + ".filter").lower():
        return None
    lvl = st.get("level") or 0
    act = (st.get("guide") or {}).get("act") or 0
    if lvl >= 80:
        target, why = "4-VERY-STRICT", _t("пізній ендгейм (80+ рівень)")
    elif st.get("in_map") or lvl >= 65:
        target, why = "3-STRICT", _t("почались мапи")
    elif lvl >= 45 or act >= 4:
        target, why = "2-SEMI-STRICT", _t("друга половина кампанії")
    else:
        return None
    if STRICTNESS.index(target) <= STRICTNESS.index(cs):
        return None
    return {"target": target, "current": cs, "style": cur.get("style") or "DEFAULT", "why": why}


def ns_name(strictness, style):
    """Назва як на сайті NeverSink: «NeverSink's filter 2 - 1-REGULAR» / «… - 0-SOFT (darkmode)»."""
    return os.path.splitext(os.path.basename(filter_path(strictness, style)))[0].strip()


def _replace_old_filter(docs, old, new):
    """Прибрати попередній фільтр плагіна. Якщо гра саме його використовує — перемкнути на новий
    (лише коли гра закрита); інакше лишити старий файл і повідомити. Повертає «pending»/«switched»/""."""
    if not old or old == new or not os.path.isfile(os.path.join(docs, old + ".filter")):
        return ""
    sel = game_filter(docs)["selected"].lower()
    if sel == (old + ".filter").lower():
        if game_running(0):
            return "pending"
        activate_filter(new, docs)
        os.remove(os.path.join(docs, old + ".filter"))
        return "switched"
    os.remove(os.path.join(docs, old + ".filter"))
    return ""


def install_filter(strictness, style, docs=None):
    docs = docs or locate()["docs"]
    if not docs:
        raise RuntimeError(_t("спершу один раз запусти PoE2 — гра створить свої теки"))
    data, tag = fetch_filter(strictness, style)
    name = ns_name(strictness, style)
    dest = os.path.join(docs, name + ".filter")
    first = not os.path.isfile(dest)
    own = (load_json(os.path.join(DATA, "filter.json"), {}) or {}).get("name") == name
    if not first and not own and not os.path.exists(dest + ".p2c.bak"):
        shutil.copy2(dest, dest + ".p2c.bak")      # файл з такою назвою поклав сам гравець — зберігаємо
    atomic_write(dest, data)
    old = load_json(os.path.join(DATA, "filter.json"), {}) or {}
    prev = old.get("name") or (FILTER_NAME if os.path.isfile(os.path.join(docs, FILTER_NAME + ".filter")) else "")
    pend = old.get("pending_old") if old.get("pending_old") not in ("", None, name) else ""
    switch = _replace_old_filter(docs, prev, name)
    if pend and pend != prev:
        sw2 = _replace_old_filter(docs, pend, name)
        if sw2 == "pending":                       # гра досі на ще старішому фільтрі
            switch, prev = "pending", pend
        elif not switch:
            switch = sw2
    st = {"tag": tag, "strictness": strictness, "style": style, "t": int(time.time()), "path": dest, "name": name}
    for k in ("custom", "last_author", "last_title"):
        if old.get(k):
            st[k] = old[k]
    if switch == "pending":
        st["pending_old"] = prev
    save_json(os.path.join(DATA, "filter.json"), st)
    return {**st, "first": first, "switch": switch}


def finish_pending(docs=None):
    """Гра закрилась — довести перемикання на новий фільтр (стару назву гра використовувала під час гри)."""
    fpath = os.path.join(DATA, "filter.json")
    st = load_json(fpath, {}) or {}
    old, new = st.get("pending_old"), st.get("name")
    if not old or not new or game_running():
        return ""
    docs = docs or locate()["docs"]
    if not docs:
        return ""
    r = _replace_old_filter(docs, old, new)
    st.pop("pending_old", None)
    save_json(fpath, st)
    return "done" if r == "switched" else ""


def filter_header(path):
    """VERSION / TYPE / STYLE із заголовка файлу NeverSink (якщо налаштування плагіна загублено)."""
    out = {}
    try:
        with open(path, encoding="utf-8", errors="ignore") as f:
            head = f.read(2048)
    except OSError:
        return out
    for k in ("VERSION", "TYPE", "STYLE"):
        m = re.search(rf"^#\s*{k}:\s*(\S+)", head, re.M)
        if m:
            out[k.lower()] = m.group(1).strip()
    return out


def recover_state(docs):
    """Немає filter.json, але гра вибрала фільтр NeverSink, — відновити стан із заголовка файлу."""
    fpath = os.path.join(DATA, "filter.json")
    if not docs or (load_json(fpath, {}) or {}).get("name"):
        return
    sel = game_filter(docs)["selected"]
    p = os.path.join(docs, sel)
    if not sel.lower().startswith("neversink's filter 2 - ") or not os.path.isfile(p):
        return
    h = filter_header(p)
    style = (h.get("style") or "DEFAULT").upper()
    style = style if style in STYLES else "DEFAULT"
    if h.get("type") not in STRICTNESS:
        return
    name = ns_name(h["type"], style)
    if (name + ".filter").lower() != sel.lower():
        return
    st = load_json(fpath, {}) or {}
    st.update(tag=h.get("version") or "", strictness=h["type"], style=style, t=int(time.time()), path=p, name=name)
    save_json(fpath, st)


def migrate_filter_name(docs=None):
    """Одноразово (0.4): Decky.filter → назва NeverSink; гра перемикається, коли закрита."""
    docs = docs or locate()["docs"]
    fpath = os.path.join(DATA, "filter.json")
    st = load_json(fpath, {}) or {}
    old = os.path.join(docs, FILTER_NAME + ".filter") if docs else ""
    if not docs or st.get("name") or not os.path.isfile(old):
        return ""
    if not st.get("strictness"):
        # 0.1–0.3 стирали свої налаштування при оновленні (Decky кличе _uninstall) — беремо з файлу
        h = filter_header(old)
        style = (h.get("style") or "DEFAULT").upper()
        if h.get("type") not in STRICTNESS:
            return ""
        st.update(strictness=h["type"], style=style if style in STYLES else "DEFAULT",
                  tag=h.get("version") or st.get("tag") or "")
    name = ns_name(st["strictness"], st.get("style") or "DEFAULT")
    if game_running(0):
        return "later"
    if not os.path.isfile(os.path.join(docs, name + ".filter")):
        shutil.copy2(old, os.path.join(docs, name + ".filter"))
    sw = _replace_old_filter(docs, FILTER_NAME, name)
    st["name"] = name
    st["path"] = os.path.join(docs, name + ".filter")
    save_json(fpath, st)
    return name if sw == "switched" else "renamed"


def game_filter(docs):
    """Який фільтр вибрано в грі і чи завантажився він (з poe2_production_Config.ini)."""
    out = {"selected": "", "loaded": ""}
    try:
        with open(os.path.join(docs, "poe2_production_Config.ini"), encoding="utf-8-sig", errors="ignore") as f:
            for ln in f:
                k, _, v = ln.strip().partition("=")
                if k == "item_filter":
                    out["selected"] = v
                elif k == "item_filter_loaded_successfully":
                    out["loaded"] = v
    except OSError:
        pass
    return out


def _proc_start(pid):
    with open(f"/proc/{pid}/stat") as f:
        ticks = int(f.read().rsplit(")", 1)[1].split()[19])
    with open("/proc/stat") as f:
        btime = int(next(ln for ln in f if ln.startswith("btime")).split()[1])
    return btime + ticks / os.sysconf("SC_CLK_TCK")


_PROC = "/proc"
_GR = {"pid": 0, "t": 0.0, "miss_at": 0.0}     # знайдений процес гри; коли востаннє не знайшли
_GR_LOCK = threading.Lock()                     # кличуть з кількох потоків (asyncio.to_thread)


def _is_game(pid):
    try:
        with open(f"{_PROC}/{pid}/cmdline", "rb") as f:
            cmd = f.read().lower()
    except OSError:
        return False
    return b"path of exile 2" in cmd and b".exe" in cmd


def _scan_game():
    """Повний обхід /proc — кількасот процесів; без кешу його робили кілька циклів щосекунди."""
    for d in os.listdir(_PROC):
        if d.isdigit() and _is_game(d):
            try:
                return int(d), _proc_start(d)
            except (OSError, ValueError, StopIteration, IndexError):
                continue
    return 0, 0.0


def game_running(max_miss_age=2.0):
    """{pid, t} процесу PathOfExile*.exe або None. Знайдений pid перевіряємо одним файлом; якщо гри нема,
    повний обхід /proc — не частіше ніж раз на max_miss_age с (0 — свіжа відповідь: перед записом конфігу гри)."""
    if not os.path.isdir(_PROC):
        return None
    with _GR_LOCK:
        if _GR["pid"]:
            if _is_game(_GR["pid"]):
                return {"pid": _GR["pid"], "t": _GR["t"]}
            _GR["pid"], _GR["miss_at"] = 0, 0.0           # гру закрили — одразу шукаємо заново
        elif max_miss_age and time.monotonic() - _GR["miss_at"] < max_miss_age:
            return None
        pid, t = _scan_game()
        if pid:
            _GR.update(pid=pid, t=t)
            return {"pid": pid, "t": t}
        _GR["miss_at"] = time.monotonic()
        return None


def activate_filter(name=None, docs=None):
    """Вибрати фільтр у грі без меню: [UI] item_filter=<name>.filter. Лише коли гра закрита."""
    docs = docs or locate()["docs"]
    if not name:
        name = (load_json(os.path.join(DATA, "filter.json"), {}) or {}).get("name") or FILTER_NAME
    name = BAD_FN.sub("", str(name)).strip(" .")
    if not name or name in (".", ".."):
        raise RuntimeError(_t("неправильна назва фільтра"))
    if game_running(0):
        raise RuntimeError(_t("гра запущена — у грі: Options → Game → Item Filter → {name}, або закрий гру", name=name))
    path = os.path.join(docs or "", CONFIG_INI)
    if not docs or not os.path.isfile(os.path.join(docs, name + ".filter")) or not os.path.isfile(path):
        raise RuntimeError(_t("спершу встанови фільтр і один раз запусти гру"))
    with open(path, "rb") as f:
        raw = f.read()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig", errors="replace")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split(nl)
    want = f"item_filter={name}.filter"
    i = next((n for n, ln in enumerate(lines) if ln.split("=", 1)[0].strip() == "item_filter"), None)
    if i is not None:
        lines[i] = want
    else:
        ui = next((n for n, ln in enumerate(lines) if ln.strip().lower() == "[ui]"), None)
        if ui is None:
            lines += ["[UI]", want]
        else:
            end = next((n for n in range(ui + 1, len(lines)) if lines[n].startswith("[")), len(lines))
            lines.insert(end, want)
    if not os.path.exists(path + ".p2c.bak"):
        shutil.copy2(path, path + ".p2c.bak")
    atomic_write(path, (b"\xef\xbb\xbf" if bom else b"") + nl.join(lines).encode("utf-8"))
    return {"selected": name + ".filter"}


def filter_status(docs=None):
    docs = docs if docs is not None else locate()["docs"]
    switched = ""
    if docs and not game_running():
        try:
            recover_state(docs)
            m = migrate_filter_name(docs)
            f = finish_pending(docs)
            switched = m if m and m not in ("later", "renamed") else ("done" if f == "done" else "")
        except Exception:  # noqa: BLE001 — статус показуємо за будь-яких умов
            pass
    st = load_json(os.path.join(DATA, "filter.json"), {}) or {}
    st["switched"] = switched
    st["game"] = game_filter(docs) if docs else {"selected": "", "loaded": ""}
    run = game_running()
    st["running"] = bool(run)
    sel = st["game"]["selected"].lower()
    name = st.get("name") or FILTER_NAME
    st["name"] = name
    custom = ((st.get("custom") or {}).get("name") or "").lower()
    st["active"] = sel == (name + ".filter").lower()
    st["custom_active"] = bool(custom) and sel == custom + ".filter"
    try:
        ft = os.path.getmtime(os.path.join(docs, name + ".filter")) if docs else None
    except OSError:
        ft = None
    st["reload_needed"] = bool(run and ft and st["active"] and ft > run["t"])
    dest = os.path.join(docs, name + ".filter") if docs else ""
    st["installed"] = bool(dest and os.path.isfile(dest))
    st["latest"] = (load_json(os.path.join(CACHE, "filter_latest.json"), {}) or {}).get("tag")   # без мережі
    st["update"] = bool(st["installed"] and st.get("latest") and st.get("tag") and
                        str(st["tag"]).split(" ")[0] != st["latest"])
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
            s["asc"] = data["ascendancy"]
            m = re.match(r"[A-Za-z]+", data["ascendancy"])
            s["base"] = m.group(0).capitalize() if m else ""
        link = str(data.get("link") or "")
        if link.startswith("https://"):
            s["link"] = link[:300]
        for k in ("author", "creator"):
            if isinstance(data.get(k), str):
                s["author"] = data[k][:60]
        s["lo"], s["hi"] = _stage_range(s["name"], data)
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
    "Druid1": "Oracle", "Druid2": "Shaman", "Duelist1": "Master at Arms",
    # 1.0 (repoe-fork ascendancies.min.json)
    "Huntress2": "Spirit Walker", "Monk1": "Martial Artist", "Sorceress3": "Disciple of Varashta",
    "Duelist2": "Knight", "Shadow1": "Assassin", "Shadow2": "Infiltrator", "Witch3b": "Abyssal Lich",
}
BASE_CLASSES = {"warrior", "ranger", "huntress", "mercenary", "monk", "sorceress", "witch", "druid", "duelist", "shadow"}


def ascendancy_name(a):
    if not a:
        return a
    if a in ASCENDANCY:
        return ASCENDANCY[a]
    m = re.fullmatch(r"([A-Za-z]+?)(\d)[a-z]?", a)
    return _t("{name} · асцендансі {n}", name=m.group(1).capitalize(), n=m.group(2)) if m else a[:1].upper() + a[1:]


_GEM_NAMES = {}


def _gem_names():
    """Офіційні назви гемів з даних гри (py_modules/gem_names.json, tools/gen_gem_names.py):
    SupportGemMartialTempo → «Rapid Attacks I», SkillGemPlayerDefault1HSword → «Sword Slash»."""
    if not _GEM_NAMES:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gem_names.json")
        _GEM_NAMES.update(load_json(p, {}) or {})
        _GEM_NAMES.setdefault("", "")                # кеш завантажено, навіть якщо файл порожній
    return _GEM_NAMES


def gem_name(gid):
    """Назва гема як у грі; якщо гема нема в таблиці (новий патч) — з ідентифікатора:
    Metadata/Items/Gems/SkillGemEarthquake → Earthquake; SupportGemFastForward → Fast Forward."""
    g = str(gid).rsplit("/", 1)[-1]
    known = _gem_names().get(g)
    if known:
        return re.sub(r"\s*:?\s*\{\d+\}", "", known).strip() or known   # «Spectre: {0}» — шаблон з даних гри
    g = re.sub(r"^(SkillGem|SupportGem|Support|SkillGem_)", "", g)
    g = re.sub(r"^Ascendancy", "", g)
    g = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", g).replace("_", " ").strip()
    g = re.sub(r"(?<=\w) (Of|The|And|To|In|On)(?= )", lambda m: " " + m.group(1).lower(), g)   # Herald of Blood
    g = re.sub(r" (Two|Three)$", lambda m: {" Two": " II", " Three": " III"}[m.group(0)], g)      # Ice Bite II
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
            "link": _https_link(str(data.get("link") or "")), "class": ascendancy_name(data.get("ascendancy") or ""),
            "description": plain(data.get("description"))[:2000],
            "skills": sorted(skills, key=lambda x: x["lv"][0]),
            "passive_stages": [{"lv": list(k), "count": v} for k, v in sorted(stages.items())],
            "passive_notes": notes[:40], "gear": gear,
            "passives_total": sum(stages.values())}


MAX_ZIP_ENTRIES = 30
IMPORTED = "imported.json"


def _dl_dir():
    return os.path.realpath(os.path.join(HOME, "Downloads"))


def delete_download(path):
    """Видалити файл зі списку «Нове в Downloads». Лише .build/.zip/.filter у ~/Downloads (або на рівень глибше,
    як шукає downloads()) — нічого іншого на пристрої цим не стерти."""
    d = _dl_dir()
    p = os.path.realpath(str(path or ""))
    rel = os.path.relpath(p, d)
    if rel.startswith("..") or os.path.isabs(rel) or rel.count(os.sep) > 1:
        raise RuntimeError(_t("файл не в Downloads"))
    if os.path.splitext(p)[1].lower() not in (".build", ".zip", ".filter") or not os.path.isfile(p):
        raise RuntimeError(_t("файл не знайдено в Downloads"))
    _to_trash(p, "downloads")


def _in_downloads(path):
    d, p = _dl_dir(), os.path.realpath(path)
    if not p.startswith(d + os.sep) or not os.path.isfile(p):
        raise RuntimeError(_t("файл не знайдено в Downloads"))
    return p


MAX_ZIP = 4 << 20          # справжній ZIP Mobalytics — кілька КБ; великі архіви (MAKO тощо) не відкриваємо


def _zip_builds(path, read=True):
    """[(ім'я, bytes|None)] — лише .build із ZIP, без шляхів усередині, з обмеженнями розміру й кількості."""
    out = []
    if os.path.getsize(path) > MAX_ZIP:
        return out
    total = 0
    with zipfile.ZipFile(path) as z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_ZIP_ENTRIES:
            raise RuntimeError(_t("у ZIP забагато файлів"))
        for i in infos:
            name = os.path.basename(i.filename.replace("\\", "/"))
            if not name.lower().endswith(".build") or i.file_size > MAX_BUILD:
                continue
            total += i.file_size
            if total > 16 << 20:
                raise RuntimeError(_t("ZIP завеликий"))
            if not read:
                out.append((os.path.splitext(name)[0], None))
                continue
            with z.open(i) as f:
                out.append((os.path.splitext(name)[0], f.read(MAX_BUILD + 1)))
    return out


def _filter_info(path):
    with open(path, "rb") as f:
        head = f.read(8192)
    ok = re.search(rb"^\s*(Show|Hide)\b", head, re.M) is not None or b"NeverSink" in head
    return ok


def _imported():
    return load_json(os.path.join(DATA, IMPORTED), {}) or {}


def downloads(home=None, since=0):
    """Нове в ~/Downloads: .build, .zip з білдами, .filter. Уже встановлене (той самий файл і час) — не показуємо."""
    d = os.path.join(home or HOME, "Downloads")
    seen = _imported()
    out = []
    pats = ("*.build", "*.zip", "*.filter")
    files = [p for pat in pats for p in glob.glob(os.path.join(d, pat))] + glob.glob(os.path.join(d, "*", "*.build"))
    for p in files:
        try:
            t = int(os.path.getmtime(p))
        except OSError:
            continue
        if t < since or seen.get(os.path.realpath(p)) == t:
            continue
        ext = os.path.splitext(p)[1].lower()
        item = {"path": p, "t": t, "kind": ext[1:], "name": os.path.splitext(os.path.basename(p))[0]}
        try:
            if ext == ".zip":
                bl = _zip_builds(p, read=False)
                if not bl:
                    continue                      # ZIP без білдів (інші архіви) — не наше
                item["builds"] = [n for n, _ in bl]
            elif ext == ".filter":
                if os.path.getsize(p) > MAX_FILTER or not _filter_info(p):
                    continue
            else:
                s = _summary(p)
                item.update(name=s["name"], **({"class": s["class"]} if s.get("class") else {}))
        except Exception:  # noqa: BLE001 — битий / недокачаний файл не ламає список
            continue
        out.append(item)
    return sorted(out, key=lambda x: -x["t"])[:30]


def _filter_name(stem, author="", title=""):
    """Назва фільтра під білд — як білд на сайті («[1.0] Trinity Cyclone - Worldcutter»);
    без назви — Build-<автор>."""
    if title:
        t = BAD_FN.sub("-", title.split(" - ")[0]).strip(" .")[:60]
        if t:
            return t
    stem = re.sub(r"\s*\(\d+\)$", "", stem)          # «config (1)» — друге завантаження Chromium
    base = author or stem
    if base.lower() in ("config", "filter", "loot filter", "lootfilter"):
        base = "Build"
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", base).strip("-")[:30] or "Build"
    return base if base.startswith("Build") else "Build-" + base


def import_bundle(paths, docs=None):
    """Встановити кілька файлів із Downloads разом: білди (у т.ч. з ZIP) і фільтр під білд.
    Битий файл не зупиняє решту; усі оброблені (і невдалі) позначаються, щоб не пропонувати знову."""
    docs = docs or locate()["docs"]
    if not docs:
        raise RuntimeError(_t("спершу один раз запусти PoE2 — гра створить свої теки"))
    builds, filt, author, errors = [], None, "", []
    ztitle = ""
    seen = _imported()
    files = []
    for p in list(paths)[:MAX_ZIP_ENTRIES]:
        try:
            files.append(_in_downloads(p))
        except RuntimeError as e:
            errors.append(f"{os.path.basename(p)}: {e}")
    for p in files:
        ext = os.path.splitext(p)[1].lower()
        try:
            if ext == ".zip":
                title = site_title(os.path.splitext(os.path.basename(p))[0])
                used = set()
                for name, raw in _zip_builds(p):
                    try:
                        inner = str((json.loads(raw.decode("utf-8-sig")) or {}).get("name") or name)
                    except (ValueError, AttributeError):
                        inner = name
                    disp = site_build_name(inner, title)
                    if disp and disp.lower() in used:
                        disp = _fit(inner)               # два варіанти з однаковою назвою — назва сайту як є
                    if disp:
                        used.add(disp.lower())
                    b = save_build(raw, name, docs, overwrite=True, display=disp, site=title if disp else None)
                    builds.append(b)
                    author = author or b.get("author", "")
                ztitle = ztitle or title
            elif ext == ".build":
                with open(p, "rb") as f:
                    b = save_build(f.read(MAX_BUILD + 1), os.path.splitext(os.path.basename(p))[0], docs, overwrite=True)
                builds.append(b)
                author = author or b.get("author", "")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{os.path.basename(p)}: {e}")
    fpath = os.path.join(DATA, "filter.json")
    st = load_json(fpath, {}) or {}
    if author:
        st["last_author"] = {"name": author, "t": int(time.time())}
    elif time.time() - (st.get("last_author") or {}).get("t", 0) < 1800:
        author = st["last_author"]["name"]          # фільтр докачався вже після ZIP білда
    if ztitle:
        st["last_title"] = {"name": ztitle, "t": int(time.time())}
    elif time.time() - (st.get("last_title") or {}).get("t", 0) < 1800:
        ztitle = st["last_title"]["name"]
    for p in files:
        if not p.lower().endswith(".filter"):
            continue
        try:
            if os.path.getsize(p) > MAX_FILTER or not _filter_info(p):
                raise RuntimeError(_t("файл не схожий на лут-фільтр"))
            with open(p, "rb") as f:
                data = f.read()
            name = _filter_name(os.path.splitext(os.path.basename(p))[0], author, ztitle)
            atomic_write(os.path.join(docs, name + ".filter"), data)
            filt = name
            st["custom"] = {"name": name, "t": int(time.time())}
        except Exception as e:  # noqa: BLE001
            errors.append(f"{os.path.basename(p)}: {e}")
    save_json(fpath, st)
    try:
        update = _track_builds(builds)
    except Exception:  # noqa: BLE001 — облік не має зривати вже виконане встановлення
        update = []
    for p in files:
        try:
            seen[p] = int(os.path.getmtime(p))
        except OSError:
            pass
    save_json(os.path.join(DATA, IMPORTED), dict(list(seen.items())[-200:]))
    if not builds and not filt and errors:
        raise RuntimeError("; ".join(errors)[:300])
    return {"builds": builds, "filter": filt, "command": f"/itemfilter {filt}" if filt else "", "errors": errors,
            "update": update}


TRACK = "tracked_builds.json"
CHECK_DAYS = 7


def _https_link(link):
    try:
        u = urllib.parse.urlparse(link)
    except ValueError:
        return ""
    return link if u.scheme == "https" and u.netloc else ""


STAGE_RE = re.compile(r"^(Act\s*\d+|Campaign|Leveling|Levelling|Early|Mid|Late|Endgame|Mapping|Stage\s*\d+|Lvl[^-]{0,12})\s-\s", re.I)


def _group_name(names):
    """Спільна назва етапів одного білда: спільний суфікс «… - Назва» або назва без префікса етапу."""
    names = [n for n in names if n]
    if not names:
        return ""
    if len(names) > 1:
        parts = [n.split(" - ") for n in names]
        suf = []
        for seg in zip(*[x[::-1] for x in parts]):
            if len(set(seg)) != 1:
                break
            suf.insert(0, seg[0])
        if suf:
            return " - ".join(suf)
    return STAGE_RE.sub("", names[0])


def _track_builds(builds):
    """Запам'ятати, з якої сторінки білд (поле link у .build), і чи повторне встановлення щось змінило.
    Повертає [{link, name, new, changed, added, stale}] — для тосту «білд оновлено / без змін»."""
    groups = {}
    for b in builds:
        link = _https_link(b.get("link") or "")
        if link:
            link = urllib.parse.urlunparse(urllib.parse.urlparse(link)._replace(fragment=""))
            groups.setdefault(link, []).append(b)
    if not groups:
        return []
    path = os.path.join(DATA, TRACK)
    tr = load_json(path, {})
    tr = tr if isinstance(tr, dict) else {}
    now = int(time.time())
    out = []
    for link, bl in groups.items():
        prev = tr.pop(link, None)                 # pop — щоб свіжий запис ішов у кінець (обрізання за давністю)
        prev = prev if isinstance(prev, dict) else {}
        changed = sum(1 for b in bl if b.get("existed") and b.get("changed"))
        added = sum(1 for b in bl if not b.get("existed"))
        new_files = {b["file"] for b in bl}
        stale = sorted(set(prev.get("files") or []) - new_files)
        site = next((b["site"] for b in bl if b.get("site")), "")
        name = (site.split(" - ")[0] if site else _group_name([b.get("name") or "" for b in bl]))[:80]
        name = name or prev.get("name") or "build"
        known = bool(prev) or any(b.get("existed") for b in bl)
        tr[link] = {"name": name, "author": bl[0].get("author") or prev.get("author", ""),
                    "files": sorted(new_files), "installed": prev.get("installed") or now, "checked": now,
                    "updated": now if (known and (changed or added)) else prev.get("updated", 0)}
        out.append({"link": link, "name": name, "new": not known, "changed": changed,
                    "added": added if known else 0, "stale": stale})
    save_json(path, dict(list(tr.items())[-100:]))
    return out


def mark_checked(link):
    """Сторінку білда відкрили — це й є перевірка оновлення (навіть якщо нічого не качали)."""
    path = os.path.join(DATA, TRACK)
    tr = load_json(path, {})
    if isinstance(tr, dict) and isinstance(tr.get(link), dict):
        tr[link]["checked"] = int(time.time())
        save_json(path, tr)


def tracked_builds(docs=None):
    """Білди з сайтів: назва, автор, коли перевіряли, чи час перевірити оновлення (≥7 днів)."""
    d = builds_dir(docs)
    tr = load_json(os.path.join(DATA, TRACK), {})
    tr = tr if isinstance(tr, dict) else {}
    now = time.time()
    out = []
    for link, e in tr.items():
        if not isinstance(e, dict):
            continue
        files = [f for f in e.get("files") or [] if d and os.path.isfile(os.path.join(d, f))]
        if not files:
            continue                             # білд видалили з гри — не нагадуємо
        days = int((now - e.get("checked", now)) // 86400)
        out.append({"link": link, "host": urllib.parse.urlparse(link).hostname or "",
                    "name": e.get("name", ""), "author": e.get("author", ""), "files": len(files),
                    "days": days, "due": days >= CHECK_DAYS, "updated": e.get("updated", 0)})
    return sorted(out, key=lambda x: -x["days"])


def import_download(path, docs=None):
    return import_bundle([path], docs)


def _stage_range(name, data):
    """(з якого рівня, до якого або None) для етапу білда.
    Mobalytics: «Lvl 23-46 - …» → 23..45; «Early Endgame» → з 65, «Endgame» → з 85.
    Maxroll: «… - Campaign / Early Mapping / Mid / Late» — рівнів у назві нема, беремо найменший явний
    level_interval скілів етапу (Campaign 1, Early Mapping 60, Mid 80, Late 92)."""
    m = RE_STAGE.search(name or "")
    if m:
        return int(m.group(1)), int(m.group(2)) - 1
    if re.match(r"(?i)early\s+endgame\b", name or ""):
        return 65, None
    if re.search(r"(?i)\bendgame\b", name or ""):
        return 65, None                             # з 85, якщо в гайді є ще й «Early Endgame» (_group_stages)
    starts = [_interval(s)[0] for s in (data.get("skills") or []) if isinstance(s, dict) and s.get("level_interval")]
    return (min(starts) if starts else 1), None


def _group_stages(out):
    """Етапи одного гайду (той самий link) — одна група: назва білда (gtitle), назва етапу як у гайді (stage),
    діапазон рівнів (hi = початок наступного етапу − 1)."""
    by = {}
    for b in out:
        by.setdefault(b.get("link") or ("name:" + b["name"]), []).append(b)
    for items in by.values():
        if any(re.match(r"(?i)early\s+endgame\b", b["name"]) for b in items):
            for b in items:                         # повний Endgame — після Early Endgame
                if re.search(r"(?i)\bendgame\b", b["name"]) and not re.match(r"(?i)early\s+endgame\b", b["name"]):
                    b["lo"] = 85
        items.sort(key=lambda b: (b.get("lo") or 1, b.get("name", "")))
        for i, b in enumerate(items):
            if b.get("hi") is None:
                b["hi"] = (items[i + 1]["lo"] - 1) if i + 1 < len(items) and items[i + 1].get("lo", 0) > b.get("lo", 0) else 100
        if len(items) < 2:
            continue
        parts = [b["name"].split(" - ") for b in items]
        if all(len(p) >= 2 for p in parts):
            first_differs = len({p[0] for p in parts}) > 1
            last_differs = len({p[-1] for p in parts}) > 1
            if first_differs and not last_differs or (first_differs and RE_STAGE.search(parts[0][0] or "")):
                labels, titles = [p[0] for p in parts], [" - ".join(p[1:]) for p in parts]
            else:
                labels, titles = [p[-1] for p in parts], [" - ".join(p[:-1]) for p in parts]
            # найповніша назва (без «...», яким обрізано довгі назви)
            title = sorted(titles, key=lambda x: (x.endswith("..."), -len(x)))[0]
            for b, lab in zip(items, labels):
                b["stage"], b["gtitle"] = lab.strip(), title.strip()
        for b in items:
            b["staged"] = True
    return out


def list_builds(docs=None):
    d = builds_dir(docs)
    if not d or not os.path.isdir(d):
        return []
    out = _group_stages([_summary(p) for p in glob.glob(os.path.join(d, "*.build"))])
    return sorted(out, key=lambda x: (-x.get("t", 0), x.get("name", "")))


def site_title(zip_stem):
    """Назва білда на сайті з імені ZIP Mobalytics («/» у назві файлу стає двома пробілами)."""
    t = re.sub(r"\s*\(\d+\)$", "", zip_stem).strip()
    return re.sub(r"\s{2,}", " / ", t)


def _fit(text, limit=MAX_BUILD_NAME):
    """Обрізати до limit байтів UTF-8 (ліміт гри невідомо в чому рахується — беремо суворіший)."""
    if len(text.encode()) <= limit:
        return text
    return text.encode()[:limit - 3].decode("utf-8", "ignore").rstrip() + "..."


def site_build_name(stage_name, title):
    """«Endgame - [1.0] Trinity Cyclone / Worldc» (обрізано сайтом) → «Endgame - Trinity Cyclone / Worldcutter».
    None — назва всередині не з цієї назви сайту (не Mobalytics): лишаємо як було."""
    parts = stage_name.split(" - ")
    stage = None
    for k in range(len(parts)):
        tail = " - ".join(parts[k:]).strip()
        if len(tail) >= 6 and title.lower().startswith(tail.lower()):
            stage = " - ".join(parts[:k]).strip()
            break
    if stage is None:
        return None
    main = re.sub(r"^\[[^\]]{1,12}\]\s*", "", title).split(" - ")[0].strip() or title
    head = f"{stage} - " if stage else ""
    if len((head + main).encode()) <= MAX_BUILD_NAME:
        return head + main
    room = max(8, MAX_BUILD_NAME - len(head.encode()) - 3)
    return _fit(head + main.encode()[:room].decode("utf-8", "ignore").rstrip() + "...")


def save_build(raw, name=None, docs=None, overwrite=False, display=None, site=None):
    """Зберегти .build (JSON). raw — bytes/str. Перевіряємо, що це справді JSON-об'єкт."""
    d = builds_dir(docs)
    if not d:
        raise RuntimeError(_t("спершу один раз запусти PoE2 — гра створить свої теки"))
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8-sig")
    if len(raw) > MAX_BUILD:
        raise RuntimeError(_t("білд завеликий"))
    try:
        data = json.loads(raw)
    except ValueError:
        raise RuntimeError(_t("це не файл білда (.build — це JSON)"))
    if not isinstance(data, dict):
        raise RuntimeError(_t("це не файл білда"))
    if display:
        data["name"] = _fit(display)
        if site and not data.get("description"):
            data["description"] = site[:300] + (f"\n{data['link']}" if data.get("link") else "")
        raw = json.dumps(data, ensure_ascii=False, indent=1)
    base = _safe_name(BAD_FN.sub("-", display) if display else (name or _summary("x.build", data)["name"]))
    if not isinstance(data.get("name"), str) or not data["name"].strip():
        data["name"] = base[:MAX_BUILD_NAME]      # name — обов'язкове поле Build Planner
        raw = json.dumps(data, ensure_ascii=False, indent=1)
    path = os.path.join(d, base + ".build")
    i = 2
    while os.path.exists(path) and (not overwrite or not _same_source(path, data)):
        path = os.path.join(d, f"{base} ({i}).build")
        i += 1
    existed, changed = os.path.isfile(path), True
    if existed:
        old = load_json(path, None)
        changed = old != data                     # порівнюємо зміст, а не форматування
    atomic_write(path, raw)
    out = _summary(path, data)
    out.update(existed=existed, changed=changed, link=str(data.get("link") or "")[:300], site=site or "")
    return out


def import_build_url(url, docs=None):
    u = _https(url)
    if (u.hostname or "").lower().endswith("mobalytics.gg"):
        raise RuntimeError(_t("Mobalytics дозволяє лише браузер — відкрий білд кнопкою «Mobalytics» і натисни Download"))
    data = http_get(u.geturl(), MAX_BUILD, accept="application/json, */*")
    name = os.path.splitext(os.path.basename(urllib.parse.unquote(u.path)))[0] or None
    return save_build(data, name if name and name.lower() not in ("build", "export", "download") else None, docs)


def _same_source(path, data):
    """Наявний білд — той самий гайд (той самий link) або той самий вміст: можна оновити на місці.
    Власний білд без посилання з тією самою назвою — ні (буде «(2)»)."""
    old = load_json(path, {}) or {}
    ol, nl = str(old.get("link") or ""), str(data.get("link") or "")
    return bool(ol and ol == nl) or old == data


def _to_trash(p, kind, days=30):
    """Замість безповоротного видалення — у кошик плагіна на 30 днів (~/.config/poe2companion/trash)."""
    d = os.path.join(DATA, "trash", kind)
    os.makedirs(d, exist_ok=True)
    shutil.move(p, os.path.join(d, f"{int(time.time())}-{os.path.basename(p)}"))
    for f in os.listdir(d):                       # старше 30 днів — геть (час у назві: move зберігає mtime)
        ts = f.split("-", 1)[0]
        if ts.isdigit() and time.time() - int(ts) > days * 86400:
            try:
                os.remove(os.path.join(d, f))
            except OSError:
                pass


def delete_build(file, docs=None):
    d = builds_dir(docs)
    if not d:
        raise RuntimeError(_t("теки гри не знайдено"))
    p = os.path.join(d, os.path.basename(file))
    if not file.endswith(".build") or not os.path.isfile(p):
        raise RuntimeError(_t("білд не знайдено"))
    _to_trash(p, "builds")


def read_build(file, docs=None):
    d = builds_dir(docs)
    if not d:
        raise RuntimeError(_t("теки гри не знайдено"))
    p = os.path.join(d, os.path.basename(file))
    data = load_json(p, None)
    if data is None:
        raise RuntimeError(_t("не вдалося прочитати білд"))
    if not isinstance(data, dict):
        raise RuntimeError(_t("не вдалося прочитати білд"))
    return {"summary": _summary(p, data), "plan": build_plan(data)}


# ------------------------------------------------------------------ Client.txt

_P = r"\[[A-Z]+ Client \d+\] "       # префікс рядка — щоб текст чату не обдурив розбір
RE_ZONE = [re.compile(_P + r"\[SCENE\] Set Source \[(?P<zone>[^\]]+)\]"),
           re.compile(_P + r": You have entered (?P<zone>.+?)\.\s*$")]
RE_GEN = re.compile(_P + r'Generating level (?P<lvl>\d+) area "(?P<area>[^"]+)"')
RE_CAMPAIGN = re.compile(r"^G\d+_")      # зони кампанії (G1_1, G2_5…); мапи, міста, схованки — ні
RE_LEVEL = re.compile(_P + r": (?P<char>\S+) \((?P<cls>[^)]+)\) is now level (?P<lvl>\d+)")
RE_DEATH = re.compile(_P + r": (?P<char>\S+) has been slain\.")
RE_WHISPER = re.compile(_P + r"@From (?:<[^>]*> )?(?P<who>[^:]+): (?P<msg>.*)$")
IGNORE_ZONES = {"(null)", "(unknown)"}
RE_LOGIN = re.compile(_P + r"Async connecting to \S*login")
RE_ACT = re.compile(r"^Act \d+$")
RE_TOWN = re.compile(r"(?i)town|hideout")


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


def client_source(client):
    """LatestClient.txt — рівно остання сесія (гра пише його поруч із Client.txt)."""
    latest = os.path.join(os.path.dirname(client), "LatestClient.txt")
    try:
        if os.path.isfile(latest) and os.path.getmtime(latest) >= os.path.getmtime(client) - 5:
            return latest
    except OSError:
        pass
    return client


RE_STAGE = re.compile(r"(?i)\bLvl\s*(\d+)\s*-\s*(\d+)")


def class_ok(asc, cls):
    """Білд (asc «Witch1» / база «Witch») підходить класу з журналу. Невідома назва класу (новий патч) —
    не відсіюємо: краще показати білд, ніж порожній трекер."""
    if not cls or not asc:
        return True
    bc = base_class(cls)
    if bc not in BASE_CLASSES:
        return True
    m = re.match(r"[A-Za-z]+", asc)
    return not m or m.group(0).lower() == bc


def base_class(cls):
    """«Master at Arms» → «duelist»: у журналі після асцендансі може стояти її назва."""
    c = str(cls or "").lower()
    for k, v in ASCENDANCY.items():
        if v.lower() == c:
            m = re.match(r"[A-Za-z]+", k)
            return m.group(0).lower() if m else c
    return c


def stage_for(level, docs=None, cls=None):
    """Етап білда в BuildPlanner під рівень персонажа: «Lvl 23-46 - …» (Mobalytics) або «Endgame» після 65.
    cls — клас персонажа з журналу (Witch, Duelist…): білди іншого класу пропускаємо."""
    if not level:
        return None
    mine = []
    for b in list_builds(docs):                   # свіжіші першими
        if not class_ok(b.get("asc"), cls):
            continue
        mine.append(b)
    for b in mine:                                # етапи гайдів (Mobalytics «Lvl a-b», Maxroll Campaign/Mid/…)
        if b.get("staged") and (b.get("lo") or 1) <= level <= (b.get("hi") or 100):
            return {"name": b.get("name") or "", "file": b["file"], "stage": b.get("stage") or ""}
    # одиночні білди з етапом у назві (без спільного посилання): «Lvl a-b», «Early Endgame» 65–84 / «Endgame»
    early = [b for b in mine if re.match(r"(?i)early\s+endgame\b", b.get("name") or "")]
    full = [b for b in mine if re.search(r"(?i)\bendgame\b", b.get("name") or "") and b not in early]
    for b in mine:
        n = b.get("name") or ""
        m = RE_STAGE.search(n)
        if m and int(m.group(1)) <= level < int(m.group(2)):
            return {"name": n, "file": b["file"]}
    if level >= 65:
        if early and (level < 85 or not full):
            return {"name": early[0].get("name") or "", "file": early[0]["file"]}
        if full:
            return {"name": full[0].get("name") or "", "file": full[0]["file"]}
    return None


def _slot_label(inv_id):
    names = {"Weapon1": _t("Зброя"), "Weapon2": _t("Зброя (2-й набір)"), "Offhand1": _t("Друга рука"),
             "Offhand2": _t("Друга рука (2-й набір)"), "Helm1": _t("Шолом"), "BodyArmour1": _t("Броня"),
             "Gloves1": _t("Рукавиці"), "Boots1": _t("Чоботи"), "Amulet1": _t("Амулет"),
             "Ring1": _t("Кільце"), "Ring2": _t("Кільце 2"), "Belt1": _t("Пояс"), "Flask1": _t("Фласка"),
             "Charm1": _t("Чарм")}
    return names.get(inv_id, inv_id or "")


_BASE_CLS = {}


def base_class_of(base):
    """Клас бази зброї/другої руки з даних гри (py_modules/base_classes.json): Corroded Longsword → Two Hand Sword."""
    if not _BASE_CLS:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "base_classes.json")
        _BASE_CLS.update(load_json(p, {}) or {})
        _BASE_CLS.setdefault("", "")
    return _BASE_CLS.get(base or "", "")


def weapon_kind(cls):
    kinds = {"Two Hand Sword": _t("дворучний меч"), "One Hand Sword": _t("одноручний меч"), "Dagger": _t("кинджал"),
             "Two Hand Axe": _t("дворучна сокира"), "One Hand Axe": _t("одноручна сокира"),
             "Two Hand Mace": _t("дворучна булава"), "One Hand Mace": _t("одноручна булава"), "Spear": _t("спис"),
             "Bow": _t("лук"), "Crossbow": _t("арбалет"), "Staff": _t("посох"), "Wand": _t("жезл"),
             "Sceptre": _t("скіпетр"), "Claw": _t("кіготь"), "Flail": _t("ціп"), "Talisman": _t("талісман"),
             "Buckler": _t("баклер"), "Focus": _t("фокус"), "Quiver": _t("сагайдак"), "TowerShield": _t("щит"),
             "CrestShield": _t("щит")}
    return kinds.get(cls or "", "")


RE_TRADE = re.compile(r"(?i)(?:I would like|I'd like) to buy your (?P<item>.+?) (?:listed for|for my) "
                      r"(?P<price>[\d.,]+ [^()]+?) in (?P<league>.+?)"
                      r"(?: \(stash tab \"(?P<tab>[^\"]*)\"; position: left (?P<x>\d+), top (?P<y>\d+)\)|\.|$)")


def trade_request(msg):
    """Шепіт з торгового сайту → {item, price, league, tab, x, y} або None."""
    m = RE_TRADE.search(msg or "")
    if not m:
        return None
    return {k: (m.group(k) or "").strip() for k in ("item", "price", "league", "tab", "x", "y")}


def _build_for(level, docs, cls):
    """(дані, назва, файл, етапний?) — етап під рівень свого класу, інакше найсвіжіший білд цього класу."""
    st = stage_for(level, docs, cls)
    if st:
        f, staged = st["file"], True
    else:
        f, staged = None, False
        for b in list_builds(docs):
            if class_ok(b.get("asc") or b.get("base"), cls):
                f = b["file"]
                break
    if not f:
        return None, "", "", False
    data = load_json(os.path.join(builds_dir(docs), f), None)
    return (data if isinstance(data, dict) else None), os.path.splitext(f)[0], f, staged


def _stage_lo(name):
    m = RE_STAGE.search(name or "")
    return int(m.group(1)) if m else 1000      # Endgame / Early Endgame — після всіх «Lvl a-b»


def _series(docs, file):
    """НАСТУПНІ етапи того самого білда (той самий link). Попередні не беремо: їхні геми автор міг прибрати."""
    allb = list_builds(docs)
    me = next((b for b in allb if b["file"] == file), None)
    if not me or not me.get("link"):
        return []
    lo = me.get("lo") or _stage_lo(me.get("name"))
    return [b["file"] for b in allb
            if b.get("link") == me["link"] and b["file"] != file and (b.get("lo") or _stage_lo(b.get("name"))) > lo]


def _is_default(d):
    return "PlayerDefault" in str(d.get("id", "")).rsplit("/", 1)[-1]


def _gem(d):
    if _is_default(d):
        return {"name": gem_name(d.get("id", "")) if _gem_names().get(str(d.get("id", "")).rsplit("/", 1)[-1])
                else _t("Базова атака"), "default": True,
                "supports": [gem_name(x if isinstance(x, str) else x.get("id", "")) for x in d.get("support_skills") or []]}
    return {"name": gem_name(d.get("id", "")),
            "supports": [gem_name(x if isinstance(x, str) else x.get("id", "")) for x in d.get("support_skills") or []]}


def gem_priority(now, persist):
    """Пріоритет прокачки за структурою білда (явних пріоритетів у файлі білда нема):
    головний скіл — найбільше сапортів (автор вкладає в нього лінки) і живе на наступних етапах;
    базова атака — в кінці. Сапорти лишаються в порядку автора (на Mobalytics перший — найважливіший)."""
    def score(e):
        return (0 if e.get("default") else 1, 2 * len(e.get("supports") or []) + persist.get(e["name"], 0))
    ranked = sorted(now, key=score, reverse=True)
    for i, e in enumerate(ranked):
        e["prio"] = i + 1
    return ranked


def build_now(level, cls=None, docs=None, ahead=6):
    """Трекер білда «що потрібно зараз»: геми (з сапортами), що відкриється найближчими рівнями
    (з усіх етапів того самого білда), поради до спорядження для рівня, нотатки до пасивок."""
    if not level:
        return None
    docs = docs or locate()["docs"]
    data, name, file, staged = _build_for(level, docs, cls)
    if not data:
        return None
    skills = [s if isinstance(s, dict) else {"id": s} for s in data.get("skills") or []]
    # базова атака без сапортів нічого не каже — лишаємо лише з сапортами
    skills = [d for d in skills if not _is_default(d) or d.get("support_skills")]
    timed = any(isinstance(d.get("level_interval"), (list, int, float)) for d in skills)
    if not staged and not timed:
        # повний білд без розкладу за рівнями (напр. експорт poe.ninja) — без «зараз/скоро» і без тостів
        return {"build": name, "level": level, "approx": True, "now": [], "soon": [],
                "all": [_gem(d) for d in skills][:12], "gear": [], "notes": []}
    now, soon, seen = [], [], set()
    for d in skills:
        a, b = _interval(d)
        e = dict(_gem(d), **{"from": a, "to": b})
        if a <= level <= b:
            now.append(e)
            seen.add(e["name"])
        elif level < a <= level + ahead:
            soon.append(e)
            seen.add(e["name"])
    sups = {e["name"]: set(e["supports"]) for e in now + soon}
    persist = {}                                   # у скількох наступних етапах автор лишає скіл
    los = {b["file"]: b.get("lo") for b in list_builds(docs)}
    for f in _series(docs, file):
        d2 = load_json(os.path.join(builds_dir(docs), f), None) or {}
        stage_from = los.get(f)
        for s in d2.get("skills") or []:
            d = s if isinstance(s, dict) else {"id": s}
            if _is_default(d) and not d.get("support_skills"):
                continue
            gname = _gem(d)["name"]
            persist[gname] = persist.get(gname, 0) + 1
            a, b = _interval(d)
            if a <= 1 and stage_from:
                a = stage_from                      # скіл на весь наступний етап — з початку етапу
            e = dict(_gem(d), **{"from": a, "to": b})
            if e["name"] in seen:
                # той самий скіл на наступному етапі з новими сапортами — показати лише нові, з початку того етапу
                au = max(a, stage_from or 0)
                new = [x for x in e["supports"] if x not in sups.get(e["name"], set())]
                if new and level < au <= level + ahead:
                    soon.append(dict(e, supports=new, upgrade=True, **{"from": au}))
                    sups.setdefault(e["name"], set()).update(new)
                continue
            if a > level + ahead:
                continue
            (now if a <= level <= b else soon).append(e)
            seen.add(e["name"])
            sups[e["name"]] = set(e["supports"])
    gear = []
    for g in data.get("inventory_slots") or data.get("items") or []:
        if not isinstance(g, dict):
            continue
        a, b = _interval(g)
        if not (a <= level <= b):
            continue
        txt = plain(g.get("additional_text") or "")
        rows = [r.strip() for r in txt.split("\n") if r.strip()] if txt else []
        first = rows[0] if rows else ""
        mods = [re.sub(r"^\d+\.\s*", "", r) for r in rows[1:] if re.match(r"^\d+\.", r)][:2]
        gear.append({"slot": _slot_label(g.get("inventory_id")), "inv": g.get("inventory_id") or "",
                     "unique": g.get("unique_name") or "", "hint": first[:60], "base": first[:60],
                     "cls": base_class_of(first), "mods": mods})
    notes = []
    for p_ in data.get("passives") or []:
        if isinstance(p_, dict) and p_.get("additional_text"):
            a, b = _interval(p_)
            if a <= level <= b or level < a <= level + ahead:
                notes.append(plain(p_["additional_text"])[:140])
    now = gem_priority(now, persist)
    return {"build": name, "level": level, "now": now, "soon": sorted(soon, key=lambda x: x["from"])[:8],
            "gear": gear[:12], "notes": notes[:6]}


LASTC = "last_char.json"


def with_last_char(st):
    """Рівень видно в журналі лише на підвищенні — запам'ятовуємо останнього персонажа між сесіями."""
    path = os.path.join(DATA, LASTC)
    if st.get("char") and st.get("level"):
        cur = {"char": st["char"], "cls": st.get("cls"), "level": st["level"]}
        if load_json(path, {}) != cur:
            save_json(path, cur)
    elif not st.get("level"):
        k = load_json(path, {}) or {}
        al = st.get("area_level") or 0
        # лише кампанія (G1_…): мапа 74 у персонажа 92 рівня — звичайна справа, не «інший персонаж»
        campaign = bool(RE_CAMPAIGN.match(st.get("area") or "")) and not st.get("town")
        if k.get("level") and not st.get("char") and campaign and al and al + 10 < k["level"]:
            # зона набагато нижча за запам'ятований рівень — грає інший персонаж: рівень приблизно за зоною
            st.update(level=al, level_guess=True, level_zone=True)
        elif k.get("level") and (not st.get("char") or st.get("char") == k.get("char")):
            st.update(char=st.get("char") or k["char"], cls=st.get("cls") or k.get("cls"), level=k["level"],
                      level_guess=True)
    return st


RE_TS = re.compile(r"^(\d{4})/(\d\d)/(\d\d) (\d\d):(\d\d):(\d\d)")


def _ts(line):
    m = RE_TS.match(line)
    if not m:
        return None
    return time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1))


def map_runs(lines, char=None, now=None):
    """Забіги мап сесії. Новий забіг — «Generating level N area "Map…"»; кінець — нова мапа або перехід
    у кампанію (G1_…). Час рахуємо лише всередині мапи: сцена з назвою мапи — «в мапі», інша — «поза»
    (схованка, повернення порталом рядка Generating не пише)."""
    runs, cur, who = [], None, None
    for ln in lines:
        t = _ts(ln)
        m = RE_GEN.search(ln)
        if m:
            area, lvl = m.group("area"), int(m.group("lvl"))
            is_map = area.lower().startswith("map") and not RE_TOWN.search(area)
            if is_map or re.match(r"^G\d+_", area):
                if cur and not cur["closed"]:
                    if cur["in_since"] and t:
                        cur["in_t"] += t - cur["in_since"]
                    cur["in_since"], cur["closed"] = None, True
                cur = None
                if is_map:
                    cur = {"area": area, "name": None, "level": lvl, "start": t, "in_t": 0.0, "in_since": t,
                           "deaths": 0, "closed": False}
                    runs.append(cur)
            continue
        for rz in RE_ZONE:
            z = rz.search(ln)
            if z and z.group("zone") not in IGNORE_ZONES and not RE_ACT.match(z.group("zone")):
                if cur and not cur["closed"]:
                    zone = z.group("zone")
                    if cur["name"] is None:
                        cur["name"] = zone
                    if zone == cur["name"]:
                        if not cur["in_since"]:
                            cur["in_since"] = t
                    elif cur["in_since"] and t:
                        cur["in_t"] += t - cur["in_since"]
                        cur["in_since"] = None
                break
        mm = RE_LEVEL.search(ln)
        if mm:
            who = who or mm.group("char")
        d = RE_DEATH.search(ln)
        if d and cur and not cur["closed"] and (not (char or who) or d.group("char") == (char or who)):
            cur["deaths"] += 1
    now = now or time.time()
    out = []
    for r in runs:
        tin = r["in_t"] + ((now - r["in_since"]) if (not r["closed"] and r["in_since"]) else 0)
        out.append({"area": r["area"], "name": r["name"] or r["area"], "level": r["level"], "start": r["start"],
                    "dur": int(tin) if tin else None, "deaths": r["deaths"], "open": not r["closed"]})
    return out


def map_summary(runs, prices=()):
    """Підсумок сесії: к-сть мап, середній час, мап/год, смерті, оцінений лут (ціни L4 під час мап, ex)."""
    done = [r for r in runs if r["dur"] and not r["open"]]
    total_t = sum(r["dur"] for r in done)
    first = min((r["start"] for r in runs if r["start"]), default=None)
    checked = [(t, ex) for t, ex in prices if first and t >= first]
    return {"maps": len(runs), "avg_s": int(total_t / len(done)) if done else None,
            "per_hour": round(len(done) / (total_t / 3600), 1) if total_t > 600 else None,
            "deaths": sum(r["deaths"] for r in runs), "checked_n": len(checked),
            "checked_ex": round(sum(ex for _n, ex in checked), 1), "last": runs[-5:][::-1]}


_CAMPAIGN = {}


def zone_guide(zone):
    """Підказка кампанії для зони: {act, tips[], rewards[]} або None."""
    if not zone:
        return None
    if not _CAMPAIGN:
        _CAMPAIGN.update(load_json(os.path.join(os.path.dirname(os.path.abspath(__file__)), "campaign.json"), {}) or {})
    g = _CAMPAIGN.get(zone) or _CAMPAIGN.get(re.sub(r"\s*\((Past|Present)\)$", "", zone))
    if not isinstance(g, dict):
        return None
    if i18n.LANG != "uk":            # мову читаємо в момент виклику
        g = dict(g, tips=g.get("tips_en") or g.get("tips") or [], rewards=g.get("rewards_en") or g.get("rewards") or [])
    return g


def session_lines(lines):
    """Лише поточна сесія гри: після останнього «***** LOG FILE OPENING *****»."""
    for i in range(len(lines) - 1, -1, -1):
        if "LOG FILE OPENING" in lines[i]:
            return lines[i + 1:]
    return lines


def parse_client(lines, char=None):
    """Стан з хвоста журналу: зона, рівень зони, персонаж, рівень, смерті, шепоти."""
    st = {"zone": None, "area": None, "area_level": None, "char": None, "cls": None, "level": None,
          "deaths": 0, "whispers": [], "zone_since": None, "town": False, "new_char": False}
    for ln in lines:
        ts = ln[:19] if re.match(r"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d", ln) else None
        if RE_LOGIN.search(ln):                 # повернення до входу / інший персонаж
            st.update(char=None, cls=None, level=None, deaths=0, zone=None, area=None, area_level=None,
                      town=False, new_char=False)
            continue
        m = RE_GEN.search(ln)
        if m:
            st["area_level"] = int(m.group("lvl"))
            st["area"] = m.group("area")
            st["town"] = bool(RE_TOWN.search(m.group("area")))
            if m.group("area") == "G1_1" and not st["char"]:
                # перша зона кампанії (Riverbank) одразу після входу — щойно створений персонаж 1-го рівня;
                # ім'я й клас журнал покаже лише на першому підвищенні рівня
                st.update(level=1, new_char=True)
            continue
        for rz in RE_ZONE:
            m = rz.search(ln)
            if m and m.group("zone") not in IGNORE_ZONES and not RE_ACT.match(m.group("zone")):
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
    lst = json.loads(http_get(f"{NINJA}/economy/leagues", 1 << 20, timeout=10))
    for lg in lst if isinstance(lst, list) else []:
        lid = str(lg.get("id") or lg.get("name") or "")
        if lid and not lid.startswith(("HC ", "Hardcore", "SSF")):
            return lid                  # перший запис — поточна ліга
    return "Standard"


KINDS = ("Currency",)


def prices(kind="Currency", lg=None):
    if kind not in KINDS:
        raise RuntimeError(_t("невідомий розділ цін"))
    cache = os.path.join(CACHE, f"prices_{kind}.json")
    c = load_json(cache, {}) or {}
    if c.get("lines") and time.time() - c.get("t", 0) < 3600:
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


def overlay_view(st):
    """Що показати на панелі: зона кампанії / мапа + етап білда: кожен скіл зараз із сапортами, що відкриється далі."""
    if not st.get("running"):
        return "", []
    title, lines = "", []
    t = st.get("tracker") or {}
    maps = st.get("maps") or {}
    if st.get("in_map"):
        title = _t("Мапа: {zone}", zone=st.get("zone"))
        if maps.get("maps"):
            avg = " · " + _t("~{n} хв/мапу", n=round(maps["avg_s"] / 60)) if maps.get("avg_s") else ""
            lines.append(_t("Мап за сесію: {n}", n=maps["maps"]) + avg +
                         (" · " + _t("смертей: {n}", n=maps["deaths"]) if maps.get("deaths") else ""))
    elif st.get("guide"):
        g = st["guide"]
        title = _t("Акт {act} · {zone}", act=g["act"], zone=st.get("zone"))
        lines += g.get("tips", [])[:1]
        if g.get("rewards"):
            lines.append(_t("Нагорода: {items}", items=", ".join(g["rewards"][:2])))
    elif st.get("zone"):
        title = st["zone"] + (" · " + _t("рівень зони {n}", n=st["area_level"]) if st.get("area_level") and not st.get("town") else "")
    if not st.get("in_map"):
        lines[:0] = ["★ " + b for b in quest_bonus(st.get("zone"))]   # не пропусти постійний бонус — першим рядком
    if st.get("level"):
        lines.append(_t("Рівень {n}", n=st["level"])
                     + (" " + (_t("(приблизно за зоною)") if st.get("level_zone") else _t("(останній відомий)"))
                        if st.get("level_guess") else "")
                     + (f" · {st['stage'].get('stage') or st['stage']['name'].split(' - ')[0]}" if st.get("stage") else ""))
    if t and not t.get("approx"):
        for g in (t.get("now") or [])[:5]:
            head = f"{g.get('prio') or '•'}. {g['name']}" if g.get("prio") else f"• {g['name']}"
            if g.get("prio") == 1:
                head += " " + _t("(качай першим)")
            lines.append(head + (": " + ", ".join(g["supports"]) if g.get("supports") else ""))
        for g in (t.get("soon") or [])[:4]:
            if g.get("upgrade"):
                what = _t("{skill} + сапорти {list}", skill=g["name"], list=", ".join(g["supports"]))
            else:
                what = g["name"] + (" + " + ", ".join(g["supports"]) if g.get("supports") else "")
            lines.append(_t("Далі з {lvl}: {what}", lvl=g["from"], what=what))
        lines += gear_lines(t.get("gear") or [])
    return title, lines


_BONUS = {}


def quest_bonus(zone):
    """Постійні бонуси кампанії в цій зоні (py_modules/quest_bonus.json), поточною мовою."""
    if not zone:
        return []
    if not _BONUS:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quest_bonus.json")
        _BONUS.update(load_json(p, {}) or {})
        _BONUS.setdefault("_about", "")
    items = _BONUS.get(zone) or _BONUS.get(re.sub(r"\s*\((Past|Present)\)$", "", zone)) or []
    lang = "uk" if i18n.LANG == "uk" else "en"
    return [b.get(lang) or b.get("en") or "" for b in items if isinstance(b, dict)]


def gear_lines(gear):
    """Що шукати зі зброї за етапом білда: «Зброя: дворучний меч (Corroded Longsword) — Adds 1 to 4 Physical Damage»;
    уніки автора для інших слотів."""
    out, uniq = [], []
    for g in gear:
        inv = g.get("inv") or ""
        if inv.startswith(("Weapon", "Offhand")):
            kind = weapon_kind(g.get("cls"))
            what = g.get("unique") or g.get("base") or ""
            if not what:
                continue
            desc = f"{kind} ({what})" if kind and what else (kind or what)
            if g.get("mods") and not g.get("unique"):
                desc += " — " + g["mods"][0]
            label = _t("2-й набір") if inv.endswith("2") else _t("Зброя")
            out.append(f"{label}: {desc}")
        elif g.get("unique"):
            uniq.append(f"{g['unique']} ({g.get('slot') or inv})")
    if uniq:
        out.append(_t("Уніки: {list}", list=", ".join(uniq[:2])))
    return out[:3]
