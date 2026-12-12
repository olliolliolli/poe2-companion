"""PoE2 Companion · розпізнавання тултіпів порівняння (R3) зі знімка gamescope.

Без PIL/numpy (їх нема в SteamOS): ffmpeg готує зображення, tesseract розпізнає.
Два проходи:
  1) увесь кадр (поріг, без масштабу) → TSV зі словами й рамками → знаходимо тултіпи
     за рядком «<КЛАС>: ITEM LEVEL N» і заголовком над ним; «EQUIPPED» — надітий;
  2) кожен тултіп окремо: вирізка ×2, `--psm 6` → точний текст модів.
Рідкість — за кольором заголовка (ffmpeg → rawvideo rgb24 → середній колір яскравих пікселів).

Результат analyze(): {"item": <текст>, "equipped": [<текст>, ...], "ms": {...}} або None, якщо на кадрі
нема порівняння (R3 у PoE2 перемикає режими — успіх визначаємо за самим кадром).
"""
import os
import re
import subprocess
import time

RE_CLASS = re.compile(r"^(?P<cls>[A-Z][A-Z' \-]+?)\s*:\s*ITEM\s+LEVEL\s+(?P<il>\d+)", re.I)
RE_EQUIPPED = re.compile(r"^\W{0,3}\w{0,2}\W{0,3}\s*EQUIPPED\b", re.I)   # «° EQUIPPED: WEAPON SET I»
RE_ACTION = re.compile(r"^\W{0,3}\w?\W{0,3}\s*(EQUIP|ENGRAVE|USE|SOCKET|INSPECT|PICK UP|DROP)\b(?!PED)", re.I)  # «x) Equip»
RE_LONE_AFFIX = re.compile(r"(^|\s)(PREFIX|SUFFIX)\s*$", re.I)    # мітка сусіднього тултіпа, що потрапила у вирізку
RE_TIER = re.compile(r"\s+[T1I]\d{1,2}$")          # «T7», OCR іноді дає «17»/«I7»
RE_AFFIX = re.compile(r"^(PREFIX|SUFFIX|IMPLICIT|RUNE|ENCHANT)\s+", re.I)

ENV = None


def _env():
    global ENV
    if ENV is None:
        ENV = {k: v for k, v in os.environ.items() if not k.startswith(("LD_", "PYTHON"))}
    return ENV


def _run(args, timeout=10, binary=False):
    r = subprocess.run(args, capture_output=True, timeout=timeout, env=_env())
    return r.stdout if binary else r.stdout.decode("utf-8", "replace")


# ---------------------------------------------------------------- ffmpeg / tesseract

def _prep(src, dst, crop=None, scale=1):
    """Сірий → інверсія → поріг: світлий текст гри стає чорним на білому (так tesseract читає найкраще)."""
    vf = []
    if crop:
        x, y, w, h = crop
        vf.append(f"crop={w}:{h}:{x}:{y}")
    if scale != 1:
        vf.append(f"scale=iw*{scale}:ih*{scale}:flags=lanczos")
    # яскравість як 0.6·(R+G+B): кольорові значення (синій холод, червоний вогонь) не губляться на порозі
    vf += ["colorchannelmixer=.6:.6:.6:0:.6:.6:.6:0:.6:.6:.6:0", "format=gray", "negate",
           "lut=y=if(gt(val\\,110)\\,255\\,0)"]
    _run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", ",".join(vf), "-frames:v", "1", dst])
    return dst


def _tsv(img, tessdir, psm):
    out = img + ".ocr"
    _run(["tesseract", img, out, "--tessdata-dir", tessdir, "-l", "eng", "--psm", str(psm),
          "-c", "tessedit_create_tsv=1"], timeout=15)
    words = []
    try:
        with open(out + ".tsv", encoding="utf-8", errors="replace") as f:
            next(f, None)
            for ln in f:
                p = ln.rstrip("\n").split("\t")
                if len(p) < 12 or not p[11].strip():
                    continue
                words.append({"block": int(p[2]), "par": int(p[3]), "line": int(p[4]),
                              "x": int(p[6]), "y": int(p[7]), "w": int(p[8]), "h": int(p[9]),
                              "conf": float(p[10]), "text": p[11].strip()})
    finally:
        for ext in (".tsv", ".txt"):
            try:
                os.remove(out + ext)
            except OSError:
                pass
    return words


def lines_of(words, min_conf=30):
    """Слова → рядки (за block/par/line з TSV) з рамкою й текстом."""
    by = {}
    for w in words:
        if w["conf"] < min_conf:
            continue
        by.setdefault((w["block"], w["par"], w["line"]), []).append(w)
    out = []
    for ws in by.values():
        ws.sort(key=lambda w: w["x"])
        x0 = min(w["x"] for w in ws)
        y0 = min(w["y"] for w in ws)
        x1 = max(w["x"] + w["w"] for w in ws)
        y1 = max(w["y"] + w["h"] for w in ws)
        out.append({"text": " ".join(w["text"] for w in ws), "x": x0, "y": y0, "w": x1 - x0, "h": y1 - y0})
    out.sort(key=lambda r: (r["y"], r["x"]))
    return out


# ---------------------------------------------------------------- пошук тултіпів

def _merge_row(lines):
    """Слова одного візуального рядка tesseract (psm 11) може розбити на кілька «рядків» — склеюємо сусідів."""
    out = []
    for r in sorted(lines, key=lambda r: (r["y"], r["x"])):
        for o in out:
            same_row = abs((o["y"] + o["h"] / 2) - (r["y"] + r["h"] / 2)) < 8
            near = 0 <= r["x"] - (o["x"] + o["w"]) < 40
            if same_row and near:
                x1 = max(o["x"] + o["w"], r["x"] + r["w"])
                o["text"] += " " + r["text"]
                o["w"] = x1 - o["x"]
                o["h"] = max(o["h"], r["h"])
                break
        else:
            out.append(dict(r))
    return out


def find_tooltips(lines):
    """Тултіп = рядок класу «… : ITEM LEVEL N» + заголовок над ним (1–2 рядки) + усе нижче до кінця.
    Повертає [{box:(x,y,w,h), header:(x,y,w,h), equipped:bool, cls, ilvl}]."""
    rows = _merge_row(lines)
    anchors = [r for r in rows if RE_CLASS.search(r["text"])]
    tips = []
    for a in anchors:
        cx = a["x"] + a["w"] / 2
        col = [r for r in rows if abs((r["x"] + r["w"] / 2) - cx) < 260 and r is not a]
        head = [r for r in col if a["y"] - 90 < r["y"] < a["y"] - 8]
        head.sort(key=lambda r: r["y"])
        below = [r for r in col if r["y"] > a["y"]]
        below.sort(key=lambda r: r["y"])
        end_y, prev, equipped = a["y"] + a["h"], a["y"], False
        for r in below:
            if r["y"] - prev > 70:                 # великий проміжок — тултіп скінчився
                break
            if any(RE_CLASS.search(o["text"]) for o in [r]):
                break                              # наступний тултіп під цим (два набори зброї)
            end_y, prev = r["y"] + r["h"], r["y"]
            if RE_EQUIPPED.search(r["text"]):
                equipped = True
                break
            if RE_ACTION.search(r["text"]):
                break
        members = head + [a] + [r for r in below if r["y"] < end_y]
        x0 = min(r["x"] for r in members)
        x1 = max(r["x"] + r["w"] for r in members)
        top = (head[0]["y"] if head else a["y"] - 40)
        hb = head[-2:] if head else []
        hx0 = min((r["x"] for r in hb), default=a["x"])
        hx1 = max((r["x"] + r["w"] for r in hb), default=a["x"] + a["w"])
        m = RE_CLASS.search(a["text"])
        tips.append({"box": (max(0, int(x0 - 60)), max(0, int(top - 14)), int(x1 - x0 + 120), int(end_y - top + 28)),
                     "header": (int(hx0), int(hb[0]["y"]) if hb else int(top), int(hx1 - hx0),
                                int((hb[-1]["y"] + hb[-1]["h"]) - hb[0]["y"]) if hb else 20),
                     "equipped": equipped, "cls": m.group("cls").strip().title(), "ilvl": int(m.group("il"))})
    return _unoverlap(tips)


def _unoverlap(tips):
    """Тултіпи стоять впритул: обрізаємо рамку, щоб вирізка не зачепила мітки PREFIX/SUFFIX сусіда."""
    for t in tips:
        x, y, w, h = t["box"]
        x1, y1 = x + w, y + h
        for o in tips:
            if o is t:
                continue
            ox, oy, ow, oh = o["box"]
            if oy >= y1 or oy + oh <= y:           # не перетинаються по вертикалі
                continue
            ocx, cx = ox + ow / 2, x + w / 2
            if ocx > cx and ox < x1:               # сусід праворуч
                x1 = max(x + 40, ox - 2)
            elif ocx < cx and ox + ow > x:         # сусід ліворуч
                x = min(x1 - 40, ox + ow + 2)
        t["box"] = (int(x), int(y), int(x1 - x), int(h))
    return tips


# ---------------------------------------------------------------- рідкість за кольором

RARITY_RGB = {                                     # кольори назв предметів PoE2
    "Normal": (200, 200, 200), "Magic": (136, 136, 255), "Rare": (255, 255, 119),
    "Unique": (175, 96, 37), "Gem": (27, 162, 155), "Currency": (170, 158, 130),
}


def rarity_of_rgb(rgb):
    r, g, b = rgb
    best, bd = "Normal", 1e9
    for name, (R, G, B) in RARITY_RGB.items():
        d = (r - R) ** 2 + (g - G) ** 2 + (b - B) ** 2
        if d < bd:
            best, bd = name, d
    return best


def header_rgb(src, box):
    """Середній колір яскравих пікселів у рамці заголовка (сам текст, без темного тла)."""
    x, y, w, h = box
    if w <= 0 or h <= 0:
        return (200, 200, 200)
    raw = _run(["ffmpeg", "-v", "error", "-i", src, "-vf", f"crop={w}:{h}:{x}:{y}", "-f", "rawvideo",
                "-pix_fmt", "rgb24", "-frames:v", "1", "-"], binary=True)
    acc, n = [0, 0, 0], 0
    for i in range(0, len(raw) - 2, 3):
        r, g, b = raw[i], raw[i + 1], raw[i + 2]
        if r + g + b > 330:
            acc[0] += r
            acc[1] += g
            acc[2] += b
            n += 1
    return tuple(c // n for c in acc) if n else (200, 200, 200)


# ---------------------------------------------------------------- текст предмета

RE_FRAME = re.compile(r"^[\[\]|(){}'`\"_\s]+|[\[\]|{}'`\"_\s]+$")


def _strip_frame(line):
    """Рамка тултіпа іноді розпізнається як «[», «|», «(» на початку чи в кінці рядка."""
    return RE_FRAME.sub("", line)


def _clean_head(line):
    """Назва предмета — ВЕЛИКИМИ (small caps). Хвости OCR («1)», «;», «wee») — без великих літер — відкидаємо."""
    toks = line.split()
    while toks and not re.search(r"[A-Z]{2}", toks[-1]):
        toks.pop()
    while toks and not re.search(r"[A-Z]{2}", toks[0]):
        toks.pop(0)
    return " ".join(toks)


def _clean_edges(line):
    """Шум OCR по краях рядка («an PHYSICAL…», «…6-9 a», «25 ‘»): короткі токени без великих літер і цифр."""
    toks = line.split()
    junk = lambda t: not re.search(r"[A-Z0-9]", t) and len(t) <= 3   # noqa: E731
    while toks and junk(toks[-1]):
        toks.pop()
    while toks and junk(toks[0]):
        toks.pop(0)
    return " ".join(toks)


def clean_mod(line):
    line = RE_AFFIX.sub("", _strip_frame(line))
    line = RE_TIER.sub("", line)
    return line.strip(" .,|—-")


def to_item_text(rarity, lines, cls=None, ilvl=None):
    """Розпізнані рядки тултіпа → PoB-подібний текст (великі літери лишаємо — сервер PoB нормалізує)."""
    lines = [_clean_edges(RE_LONE_AFFIX.sub("", _strip_frame(ln)).strip()) for ln in lines]
    lines = [ln for ln in lines if ln]
    ci = next((i for i, ln in enumerate(lines) if RE_CLASS.search(ln)), None)
    head = lines[:ci] if ci is not None else lines[:1]
    body = lines[ci + 1:] if ci is not None else lines[1:]
    head = [_clean_head(h) for h in head]
    head = [h for h in head if len(re.sub(r"[^A-Za-z]", "", h)) >= 3][-2:]
    props, mods = [], []
    for ln in body:
        if RE_EQUIPPED.search(ln) or RE_ACTION.search(ln):
            break
        if re.search(r"[A-Za-z]", ln) is None:
            continue
        if RE_AFFIX.search(ln) or re.search(r"\d\(\d", ln) or re.match(r"^[+\-]?\d", ln):
            mods.append(clean_mod(ln))
        elif ":" in ln:
            props.append(ln)
        else:
            mods.append(clean_mod(ln))
    out = [f"Rarity: {rarity}"] + head + ["--------"]
    if ci is not None:
        out.append(lines[ci])
    out += props
    if mods:
        out += ["--------"] + [m for m in mods if m]
    return "\n".join(out)


def ocr_tooltip(src, tip, tessdir, work):
    img = _prep(src, os.path.join(work, f"tip_{tip['box'][0]}_{tip['box'][1]}.png"), crop=tip["box"], scale=2)
    try:
        words = _tsv(img, tessdir, 6)
    finally:
        try:
            os.remove(img)
        except OSError:
            pass
    return [r["text"] for r in lines_of(words, min_conf=20)]


def analyze(src, tessdir, work="/tmp"):
    """Знімок → {"item", "equipped": [...], "ms"} або None, якщо на кадрі нема порівняння з надітим."""
    t0 = time.time()
    full = _prep(src, os.path.join(work, "p2c_full.png"))
    try:
        words = _tsv(full, tessdir, 11)
    finally:
        try:
            os.remove(full)
        except OSError:
            pass
    t1 = time.time()
    tips = find_tooltips(lines_of(words))
    eq = [t for t in tips if t["equipped"]]
    new = [t for t in tips if not t["equipped"]]
    if not eq or not new:
        return None
    from concurrent.futures import ThreadPoolExecutor

    def one(t):                                    # тултіпи паралельно: tesseract однопотоковий, ядер вистачає
        rar = rarity_of_rgb(header_rgb(src, t["header"]))
        return to_item_text(rar, ocr_tooltip(src, t, tessdir, work), t["cls"], t["ilvl"])

    with ThreadPoolExecutor(max_workers=3) as ex:
        texts = list(ex.map(one, [new[0]] + eq))
    res = {"item": texts[0], "equipped": texts[1:]}
    res["ms"] = {"find": int((t1 - t0) * 1000), "total": int((time.time() - t0) * 1000)}
    return res


if __name__ == "__main__":                         # ручна перевірка на пристрої: python3 tipocr.py shot.png tessdir
    import json
    import sys
    print(json.dumps(analyze(sys.argv[1], sys.argv[2]), ensure_ascii=False, indent=1))
