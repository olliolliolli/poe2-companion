#!/usr/bin/python3 -I
"""PoE2 Companion · панель поверх гри (окремий процес, gamescope external overlay на DISPLAY=:0).

Не торкається процесу гри: gamescope лише накладає наше прозоре вікно під час композиції
(так само працює вбудований оверлей продуктивності Steam — mangoapp). Фокус не бере, дотики проходять наскрізь.

gamescope 3.16 малює ОДИН external overlay — той, у кого найбільша _NET_WM_WINDOW_OPACITY (нічия → верхнє вікно).
Лічильник FPS Steam (mangoapp) — теж такий шар. Щоб було видно і FPS, і панель, ми КОПІЮЄМО картинку mangoapp
у свій шар: його вікно малюється далі, навіть коли gamescope показує наше. Поки є що копіювати — забираємо слот
(OPAQUE + raise). Лічильник вимкнений (mangoapp сховав вікно) або копія не вдалася — поступаємося (YIELD),
тож FPS Steam не зникає ніколи. Панелі нема (show=False, бібліотека Steam) — opacity 0, mangoapp показує себе сам.

stdin: по рядку JSON {"title": str, "lines": [str], "show": bool, "pos": "left"|"right", "scale": float}
"""
import json
import os
import re
import subprocess
import sys
import time
import warnings

import gi
warnings.simplefilter("ignore", DeprecationWarning)   # Gdk.Screen.get_width — у GTK3 ще працює
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gtk, Gdk, GLib, GdkX11  # noqa: E402
import cairo  # noqa: E402

OPAQUE = 0xFFFFFFFF         # копіюємо лічильник Steam у себе → наш шар має виграти
YIELD = 0xFFFFFFFE          # копії нема → поступаємося видимому mangoapp (як до 1.3)
MIRROR_MS = 500             # mangoapp сам оновлює цифри раз на 500 мс (fps_sampling_period)
MARGIN = 48                 # запас навколо лічильника: виріс (змінили рівень) → повне сканування
RESCAN_S = 5.0
GOLD = (0.83, 0.68, 0.38)
RED = (0.88, 0.21, 0.17)
BONE = (0.91, 0.86, 0.77)
state = {"title": "", "lines": [], "show": False, "pos": "left", "scale": 1.0, "note": None}
# xid вікна mangoapp; pb — копія лічильника; box — його межі (x0, y0, x1, y1) на екрані
mirror = {"xid": 0, "find_at": 0.0, "scan_at": 0.0, "raised_at": 0.0, "pb": None, "box": None}
shown = {"opacity": 0}


def xprop(xid, name, val):
    subprocess.run(["xprop", "-id", str(xid), "-f", name, "32c", "-set", name, str(val)], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
win.set_title("PoE2 Companion overlay")
win.set_decorated(False)
win.set_app_paintable(True)
win.set_accept_focus(False)
win.set_skip_taskbar_hint(True)
vis = win.get_screen().get_rgba_visual()
if vis:
    win.set_visual(vis)
win.realize()                                    # X-вікно є, але ще не замаплене
xid = GdkX11.X11Window.get_xid(win.get_window())
xprop(xid, "GAMESCOPE_EXTERNAL_OVERLAY", 1)      # до показу — інакше gamescope на мить вважає його звичайним
xprop(xid, "_NET_WM_WINDOW_OPACITY", 0)          # спершу прихована
win.input_shape_combine_region(cairo.Region())   # кліки й дотики — наскрізь
scr = win.get_screen()
dpy = GdkX11.X11Display.get_default()


def _fit(*_a):
    """gamescope розтягує вікно на екран лише при показі; після перемикання на ТВ — підганяємо самі."""
    win.move(0, 0)
    win.resize(scr.get_width(), scr.get_height())


scr.connect("size-changed", _fit)
_fit()


# ---------------- копія лічильника FPS Steam (mangoapp)

def _find_mango():
    try:
        out = subprocess.run(["xwininfo", "-root", "-children"], capture_output=True, text=True, timeout=2).stdout
    except Exception:  # noqa: BLE001
        return 0
    for ln in out.splitlines():
        if '"mangoapp overlay window"' in ln:
            m = re.match(r"\s*(0x[0-9a-fA-F]+)", ln)
            if m:
                return int(m.group(1), 16)
    return 0


def _mango_shown():
    """Лічильник увімкнений? mangoapp сам ставить собі GAMESCOPE_EXTERNAL_OVERLAY=0 і ховає вікно на рівні 0,
    але вміст вікна лишається старим кадром (перевірено) — тож дивимось на атом, а не на пікселі."""
    try:
        r = subprocess.run(["xprop", "-id", str(mirror["xid"]), "GAMESCOPE_EXTERNAL_OVERLAY"],
                           capture_output=True, text=True, timeout=2)
    except Exception:  # noqa: BLE001
        return False
    if r.returncode != 0:                         # BadWindow — mangoapp перезапустили, шукаємо нове вікно
        mirror["xid"] = 0
        return False
    return r.stdout.rstrip().endswith("= 1")


def _grab(x, y, w, h):
    """Шматок вікна mangoapp (з альфою) або None. Помилка X → вікна вже нема (mangoapp перезапустили)."""
    pb, size = None, None
    GdkX11.X11Display.error_trap_push(dpy)
    try:
        fw = GdkX11.X11Window.foreign_new_for_display(dpy, mirror["xid"])
        if fw is not None:
            _gx, _gy, gw, gh = fw.get_geometry()          # живий XGetGeometry; за межі вікна — BadMatch
            size = (gw, gh)
            w, h = min(w, gw - x), min(h, gh - y)
            if w > 0 and h > 0:
                pb = Gdk.pixbuf_get_from_window(fw, x, y, w, h)
    finally:
        if GdkX11.X11Display.error_trap_pop(dpy):
            pb, size = None, None
    if size is None:
        mirror["xid"] = 0
    return pb


def _bbox(pb):
    """Межі непрозорих пікселів (x0, y0, x1, y1) у координатах pixbuf або None."""
    if pb is None or not pb.get_has_alpha():
        return None
    px, w, h, rs = pb.get_pixels(), pb.get_width(), pb.get_height(), pb.get_rowstride()
    x0, y0, x1, y1 = w, -1, 0, 0
    for y in range(h):
        a = px[y * rs:y * rs + w * 4][3::4]
        if a.strip(b"\0"):
            x0 = min(x0, len(a) - len(a.lstrip(b"\0")))
            x1 = max(x1, len(a.rstrip(b"\0")))
            y0 = y if y0 < 0 else y0
            y1 = y + 1
    return (x0, y0, x1, y1) if y0 >= 0 else None


def _full_scan():
    pb = _grab(0, 0, scr.get_width(), scr.get_height())
    b = _bbox(pb)
    if b is None:
        return None, None
    return pb.new_subpixbuf(b[0], b[1], b[2] - b[0], b[3] - b[1]).copy(), b


def _capture():
    """(pixbuf, box) поточного лічильника або (None, None), коли його не видно."""
    now = time.monotonic()
    if not mirror["xid"]:
        if now < mirror["find_at"]:
            return None, None
        mirror["find_at"] = now + 3
        mirror["xid"] = _find_mango()
        if not mirror["xid"]:
            return None, None
    if not _mango_shown():
        mirror["scan_at"] = 0.0                   # увімкнуть — оглянути одразу
        return None, None
    box = mirror["box"]
    if box is None:                               # лічильник щойно з'явився: повний огляд, порожньо — повтор за 2 с
        if now < mirror["scan_at"]:
            return None, None
        pb, box = _full_scan()
        mirror["scan_at"] = now + (RESCAN_S if box else 2.0)
        return pb, box
    W, H = scr.get_width(), scr.get_height()
    rx0, ry0 = max(0, box[0] - MARGIN), max(0, box[1] - MARGIN)
    rx1, ry1 = min(W, box[2] + MARGIN), min(H, box[3] + MARGIN)
    pb = _grab(rx0, ry0, rx1 - rx0, ry1 - ry0)
    b = _bbox(pb)
    if b is None:                                 # порожньо (лічильник переїхав?) — повний огляд на наступному тіку
        mirror["scan_at"] = 0.0
        return None, None
    nb = (rx0 + b[0], ry0 + b[1], rx0 + b[2], ry0 + b[3])
    grew = (nb[0] == rx0 > 0) or (nb[1] == ry0 > 0) or (nb[2] == rx1 < W) or (nb[3] == ry1 < H)
    if grew or now >= mirror["scan_at"]:           # змінили рівень у QAM — лічильник виріс; або планова перевірка
        mirror["scan_at"] = now + RESCAN_S
        return _full_scan()
    return pb.new_subpixbuf(b[0], b[1], b[2] - b[0], b[3] - b[1]).copy(), nb


def _mirror_tick():
    try:
        pb, box = _capture() if _panel_on() else (None, None)
    except Exception:  # noqa: BLE001 — копія не критична: не вийшло → поступаємося mangoapp
        pb, box = None, None
    old = mirror["box"]
    mirror["pb"], mirror["box"] = pb, box
    if box != old:
        win.queue_draw()                          # лічильник з'явився/зник/змінив розмір — панель могла посунутись
    elif box:
        win.queue_draw_area(box[0], box[1], box[2] - box[0], box[3] - box[1])
    GLib.idle_add(_sync_opacity)                  # після перемальовування: спершу копія, потім забираємо слот
    return True


# ---------------- панель

# toy API cairo бере один шрифт (Noto) без запасних — цих гліфів у ньому нема, малюються квадратиками
_GLYPH = str.maketrans({"★": "•", "→": "->", "≥": ">=", "≈": "~"})


def fix(t):
    return str(t or "").translate(_GLYPH)


def _cut(cr, text, width):
    """Обрізати з «…», якщо не влазить (довга назва зони чи гему)."""
    if cr.text_extents(text).x_advance <= width:
        return text
    while len(text) > 1 and cr.text_extents(text + "…").x_advance > width:
        text = text[:-1]
    return text + "…"


def _wrap(cr, text, width):
    words, out, cur = [_cut(cr, w, width) for w in text.split()], [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if cr.text_extents(t).x_advance > width and cur:
            out.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        out.append(cur)
    return out or [""]


def _place(W, H, k, box_w, h):
    """Куди поставити панель, щоб не налізла на скопійований лічильник FPS."""
    m = 16 * k
    top = 8 * k                                   # у самому верху екрана
    left, right = m, W - box_w - m
    first, other = (right, left) if state["pos"] == "right" else (left, right)
    mb = mirror["box"] if mirror["pb"] is not None else None
    if not mb:
        return first, top
    below = mb[3] + 12 * k
    beside = mb[2] + 12 * k                       # праворуч від лічильника FPS, теж угорі
    for x, y in ((first, top), (beside, top), (other, top), (first, below), (other, below)):
        if x < 0 or x + box_w > W:
            continue
        clash = x < mb[2] and x + box_w > mb[0] and y < mb[3] and y + h > mb[1]
        if not clash and y + h <= H - m:
            return x, y
    return first, below


def draw(w, cr):
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    if not _panel_on():
        return False
    cr.set_operator(cairo.OPERATOR_OVER)
    if mirror["pb"] is not None:                  # лічильник FPS Steam — як його намалював mangoapp
        Gdk.cairo_set_source_pixbuf(cr, mirror["pb"], mirror["box"][0], mirror["box"][1])
        cr.paint()
    W, H = w.get_allocated_width(), w.get_allocated_height()
    k = max(0.6, H / 1200.0) * float(state.get("scale") or 1.0)
    if state.get("note"):
        _draw_note(cr, W, H, k, state["note"])
    if not (state["title"] or state["lines"]):
        return False
    fs, ts, pad, box_w = 19 * k, 22 * k, 13 * k, 560 * k
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    rows = []
    for ln in state["lines"][:17]:
        warn = str(ln).startswith(("★", "Нагорода", "Скоро", "Далі", "Reward", "Soon", "Next"))   # золотим (uk/en) — і перенесені частини теж; до fix(): ★ ще на місці
        for i, part in enumerate(_wrap(cr, fix(ln), box_w - 3 * pad)):
            rows.append((("  " + part) if i else part, warn))
    rows = rows[:21]
    lh = fs * 1.35
    h = pad * 2 + (ts * 1.4 if state["title"] else 0) + lh * len(rows)
    x, y = _place(W, H, k, box_w, h)
    # панель у стилі плагіна: темний камінь, червона рамка, золотий заголовок
    cr.set_source_rgba(0.07, 0.03, 0.03, 0.88)
    cr.rectangle(x, y, box_w, h)
    cr.fill()
    cr.set_source_rgba(*RED, 0.85)
    cr.set_line_width(max(1.0, 1.5 * k))
    cr.rectangle(x + 0.5, y + 0.5, box_w - 1, h - 1)
    cr.stroke()
    cy = y + pad
    if state["title"]:
        cr.select_font_face("Serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        cr.set_font_size(ts)
        cr.set_source_rgb(*GOLD)
        cr.move_to(x + pad, cy + ts)
        cr.show_text(_cut(cr, fix(state["title"]), box_w - 2 * pad))
        cy += ts * 1.4
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    for r, warn in rows:
        cr.set_source_rgb(*(GOLD if warn else BONE))
        cr.move_to(x + pad, cy + fs)
        cr.show_text(r)
        cy += lh
    return False


VERDICT_RGB = {"good": (0.45, 0.80, 0.40), "no": (0.88, 0.21, 0.17), "ok": (0.83, 0.68, 0.38)}


def _draw_note(cr, W, H, k, note):
    """Картка після L4 (ціна предмета / вердикт вейстоуна) у стилі тултіпа PoE2: по центру внизу,
    над підказками кнопок гри. Рамка — золота для ціни, колір вердикту для вейстоуна."""
    fs, ts, ps, pad = 18 * k, 21 * k, 26 * k, 14 * k
    lines = [fix(x) for x in (note.get("lines") or []) if x][:3]
    big = fix(note.get("big"))
    note = dict(note, title=fix(note.get("title")))
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    box_w = min(W - 40 * k, max(420 * k, max([cr.text_extents(x).x_advance for x in lines] or [0]) + 2 * pad))
    lh = fs * 1.35
    h = pad * 2 + ts * 1.4 + (ps * 1.35 if big else 0) + lh * len(lines)
    x, y = (W - box_w) / 2, H - h - 120 * k
    col = VERDICT_RGB.get(note.get("verdict"), GOLD)
    cr.set_source_rgba(0.05, 0.03, 0.02, 0.92)
    cr.rectangle(x, y, box_w, h)
    cr.fill()
    cr.set_source_rgba(*col, 0.95)
    cr.set_line_width(max(1.5, 2 * k))
    cr.rectangle(x + 1, y + 1, box_w - 2, h - 2)
    cr.stroke()
    cy = y + pad
    cr.select_font_face("Serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(ts)
    cr.set_source_rgb(*col)
    title = _cut(cr, str(note.get("title") or ""), box_w - 2 * pad)
    cr.move_to(x + (box_w - cr.text_extents(title).x_advance) / 2, cy + ts)
    cr.show_text(title)
    cy += ts * 1.4
    if big:                                       # сама ціна — велика, золотом, по центру
        cr.set_font_size(ps)
        cr.set_source_rgb(*GOLD)
        big = _cut(cr, big, box_w - 2 * pad)
        cr.move_to(x + (box_w - cr.text_extents(big).x_advance) / 2, cy + ps)
        cr.show_text(big)
        cy += ps * 1.35
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    for ln in lines:
        ln = _cut(cr, ln, box_w - 2 * pad)
        cr.set_source_rgb(*BONE)
        cr.move_to(x + (box_w - cr.text_extents(ln).x_advance) / 2, cy + fs)
        cr.show_text(ln)
        cy += lh


win.connect("draw", draw)


def _panel_on():
    return bool(state["show"] and (state["title"] or state["lines"] or state.get("note")))


def _sync_opacity():
    want = (OPAQUE if mirror["pb"] is not None else YIELD) if _panel_on() else 0
    now = time.monotonic()
    if want != shown["opacity"]:
        xprop(xid, "_NET_WM_WINDOW_OPACITY", want)    # 0 — gamescope шар не малює і не вибирає
        shown["opacity"] = want
        if want == OPAQUE:
            win.get_window().raise_()                 # нічия з mangoapp (обидва OPAQUE) → виграє верхнє вікно
            mirror["raised_at"] = now
    elif want == OPAQUE and now - mirror["raised_at"] > 5:
        win.get_window().raise_()                     # mangoapp замапився наново (рівень 0 → N) і став вище
        mirror["raised_at"] = now
    return False


buf = b""


def split_lines(data):
    """Повні JSON-рядки з буфера + залишок (кілька повідомлень можуть прийти одним шматком)."""
    *done, rest = data.split(b"\n")
    msgs = []
    for line in done:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict):
            msgs.append(m)
    return msgs, rest


def apply(msg):
    was = _panel_on()
    state.update({k: v for k, v in msg.items() if k in ("title", "lines", "show", "pos", "scale", "note")})
    if _panel_on() == was:
        return
    if was:                                           # сховали панель — копію скидаємо й ховаємось одразу
        mirror["pb"], mirror["box"], mirror["scan_at"] = None, None, 0.0
        _sync_opacity()
    else:
        _mirror_tick()                                # показали — одразу підхопити лічильник (слот — після малювання)


def on_stdin(src, cond):
    global buf
    chunk = os.read(sys.stdin.fileno(), 65536)
    if not chunk:
        Gtk.main_quit()                          # плагін закрив канал — виходимо
        return False
    msgs, buf = split_lines(buf + chunk)
    for m in msgs:
        apply(m)
    if msgs:
        win.queue_draw()
    return True


GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, on_stdin)
GLib.timeout_add(MIRROR_MS, _mirror_tick)
win.show_all()
print(json.dumps({"ready": True, "xid": xid}), flush=True)
Gtk.main()
