#!/usr/bin/python3 -I
"""PoE2 Companion · панель поверх гри (окремий процес, gamescope external overlay на головному Xwayland, зазвичай :0).

Не торкається процесу гри: gamescope лише накладає наше прозоре вікно під час композиції
(так само працює вбудований оверлей продуктивності Steam — mangoapp). Фокус не бере, дотики проходять наскрізь.

gamescope 3.16 малює ОДИН external overlay — той, у кого найбільша _NET_WM_WINDOW_OPACITY (нічия → верхнє вікно).
Лічильник FPS Steam (mangoapp) — теж такий шар. Щоб було видно і FPS, і панель, ми КОПІЮЄМО картинку mangoapp
у свій шар: його вікно малюється далі, навіть коли gamescope показує наше. Поки є що копіювати — забираємо слот
(OPAQUE + raise). Лічильник вимкнений (mangoapp сховав вікно) або копія не вдалася — поступаємося (YIELD),
тож FPS Steam не зникає ніколи. Панелі нема (show=False, бібліотека Steam) — opacity 0, mangoapp показує себе сам.

stdin: по рядку JSON {"title": str, "lines": [str], "show": bool, "pos": "left"|"right", "scale": float,
"note": dict|None, "app": int}. Кожне повідомлення — повний знімок стану. Панель видно, лише коли на екрані гра "app":
фокус (GAMESCOPE_FOCUSED_APP_GFX) процес бачить сам — підписка на PropertyNotify кореня, без опитування й без xprop.
Виходить на EOF stdin: ядро закриває канал, хоч би як помер бекенд (навіть SIGKILL), — надійніше за перевірку PID.

Атоми X — через ctypes libX11 на окремих з'єднаннях. Ідея (головний Xwayland за GAMESCOPE_XWAYLAND_SERVER_ID = 0,
GAMESCOPE_FOCUSED_APP через Xlib замість xprop) — з silverfoxy/decktation (MIT, backend/src/recording_overlay.py і
recording_overlay_manager.py); код написано заново. Помилки X на цих з'єднаннях (BadWindow, коли mangoapp
перезапустили) обробник GDK ігнорує як «display not opened by GDK» (перевірено на пристрої 13.12).
"""
import ctypes
import json
import os
import re
import sys
import time
import warnings

# ---------------- Xlib через ctypes

X = ctypes.CDLL("libX11.so.6")
VP, UL, L, I, CP = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long, ctypes.c_int, ctypes.c_char_p
X.XOpenDisplay.restype, X.XOpenDisplay.argtypes = VP, [CP]
X.XCloseDisplay.argtypes = [VP]
X.XDefaultRootWindow.restype, X.XDefaultRootWindow.argtypes = UL, [VP]
X.XInternAtom.restype, X.XInternAtom.argtypes = UL, [VP, CP, I]
X.XGetWindowProperty.restype = I
X.XGetWindowProperty.argtypes = [VP, UL, UL, L, L, I, UL, ctypes.POINTER(UL), ctypes.POINTER(I),
                                 ctypes.POINTER(UL), ctypes.POINTER(UL), ctypes.POINTER(VP)]
X.XChangeProperty.argtypes = [VP, UL, UL, UL, I, I, VP, I]
X.XSelectInput.argtypes = [VP, UL, L]
X.XQueryTree.restype = I
X.XQueryTree.argtypes = [VP, UL, ctypes.POINTER(UL), ctypes.POINTER(UL), ctypes.POINTER(VP),
                         ctypes.POINTER(ctypes.c_uint)]
X.XFetchName.restype, X.XFetchName.argtypes = I, [VP, UL, ctypes.POINTER(VP)]
X.XPending.restype, X.XPending.argtypes = I, [VP]
X.XNextEvent.argtypes = [VP, VP]
X.XConnectionNumber.restype, X.XConnectionNumber.argtypes = I, [VP]
X.XSync.argtypes = [VP, I]
X.XFlush.argtypes = [VP]
X.XFree.argtypes = [VP]

XA_CARDINAL = 6
PROPERTY_NOTIFY = 28
PROPERTY_CHANGE_MASK = 1 << 22


class XPropertyEvent(ctypes.Structure):
    _fields_ = [("type", I), ("serial", UL), ("send_event", I), ("display", VP), ("window", UL), ("atom", UL),
                ("time", UL), ("state", I)]


class XEvent(ctypes.Union):
    _fields_ = [("type", I), ("xproperty", XPropertyEvent), ("pad", L * 24)]


def _atom(dpy, name, create=False):
    return X.XInternAtom(dpy, name, 0 if create else 1)


def _card(dpy, win, atom):
    """Перше число CARDINAL/32 властивості; None — властивості чи атома нема; False — помилка X (вікна вже нема)."""
    if not atom:
        return None
    at, af, n, after, data = UL(), I(), UL(), UL(), VP()
    ok = X.XGetWindowProperty(dpy, win, atom, 0, 1, 0, XA_CARDINAL, ctypes.byref(at), ctypes.byref(af),
                              ctypes.byref(n), ctypes.byref(after), ctypes.byref(data))
    try:
        if ok == 0 and af.value == 32 and n.value >= 1 and data.value:
            return ctypes.cast(data, ctypes.POINTER(UL))[0] & 0xFFFFFFFF   # формат 32 у Xlib — native long
        return None if ok == 0 else False
    finally:
        if data.value:
            X.XFree(data)


def display_candidates(hint, sockets):
    """Порядок перевірки дисплеїв: підказка з DISPLAY, далі сокети /tmp/.X11-unix/X<N> за номером."""
    out = [hint] if hint else []
    out += [":" + n[1:] for n in sorted(sockets, key=lambda n: (len(n), n)) if re.fullmatch(r"X\d+", n)]
    return list(dict.fromkeys(out))


def _find_display():
    """Головний Xwayland gamescope (GAMESCOPE_XWAYLAND_SERVER_ID = 0): там Steam, атоми GAMESCOPE_FOCUSED_* і
    external overlay; гра — на іншому (:1). До ініціалізації GTK читаємо лише корінь, тож помилок X тут не буває."""
    try:
        socks = os.listdir("/tmp/.X11-unix")
    except OSError:
        socks = []
    for name in display_candidates(os.environ.get("DISPLAY") or ":0", socks):
        d = X.XOpenDisplay(name.encode())
        if not d:
            continue
        if _card(d, X.XDefaultRootWindow(d), _atom(d, b"GAMESCOPE_XWAYLAND_SERVER_ID")) == 0:
            return name, d
        X.XCloseDisplay(d)
    return None, None


DISPLAY, XEV = _find_display()             # XEV — лише події кореня й фокус; решта запитів — на XW
if not DISPLAY:
    print("overlay: no gamescope Xwayland (GAMESCOPE_XWAYLAND_SERVER_ID = 0)", file=sys.stderr, flush=True)
    sys.exit(3)
os.environ["DISPLAY"] = DISPLAY             # GTK відкриє той самий дисплей
XW = X.XOpenDisplay(DISPLAY.encode())
ROOT = X.XDefaultRootWindow(XEV)
A_GFX = _atom(XEV, b"GAMESCOPE_FOCUSED_APP_GFX")
A_APP = _atom(XEV, b"GAMESCOPE_FOCUSED_APP")
A_EXT = _atom(XW, b"GAMESCOPE_EXTERNAL_OVERLAY", create=True)
A_OPACITY = _atom(XW, b"_NET_WM_WINDOW_OPACITY", create=True)

import gi  # noqa: E402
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
state = {"title": "", "lines": [], "show": False, "pos": "left", "scale": 1.0, "note": None, "app": None}
focus = {"app": None}       # чия картинка зараз на екрані (appid) — з атомів кореня
# xid вікна mangoapp; pb — копія лічильника; box — його межі (x0, y0, x1, y1) на екрані
mirror = {"xid": 0, "find_at": 0.0, "scan_at": 0.0, "raised_at": 0.0, "pb": None, "box": None}
shown = {"opacity": 0}


def set_card(xid, atom, val):
    """CARDINAL/32 на вікні (замість xprop -set). XSync — щоб сервер обробив раніше за наступний запит GDK (map, raise)."""
    v = UL(val)
    X.XChangeProperty(XW, xid, atom, XA_CARDINAL, 32, 0, ctypes.byref(v), 1)
    X.XSync(XW, 0)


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
set_card(xid, A_EXT, 1)                          # до показу — інакше gamescope на мить вважає його звичайним
set_card(xid, A_OPACITY, 0)                      # спершу прихована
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
    """xid вікна mangoapp серед дітей кореня (замість xwininfo -root -children) або 0."""
    root_r, parent, kids, n = UL(), UL(), VP(), ctypes.c_uint()
    if not X.XQueryTree(XW, ROOT, ctypes.byref(root_r), ctypes.byref(parent), ctypes.byref(kids), ctypes.byref(n)):
        return 0
    found = 0
    try:
        arr = ctypes.cast(kids, ctypes.POINTER(UL))
        for i in range(n.value):
            name = VP()
            if X.XFetchName(XW, arr[i], ctypes.byref(name)) and name.value:   # вікно могло зникнути — тоді 0
                title = ctypes.string_at(name.value)
                X.XFree(name)
                if title == b"mangoapp overlay window":
                    found = arr[i]
                    break
    finally:
        if kids.value:
            X.XFree(kids)
    return found


def _mango_shown():
    """Лічильник увімкнений? mangoapp сам ставить собі GAMESCOPE_EXTERNAL_OVERLAY=0 і ховає вікно на рівні 0,
    але вміст вікна лишається старим кадром (перевірено) — тож дивимось на атом, а не на пікселі."""
    v = _card(XW, mirror["xid"], A_EXT)
    if v is False:                                # BadWindow — mangoapp перезапустили, шукаємо нове вікно
        mirror["xid"] = 0
        return False
    return v == 1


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
    """Є що показати й на екрані саме гра. Без "app" (старий бекенд) — як раніше, лише за "show"."""
    app = state.get("app")
    return bool(state["show"] and (state["title"] or state["lines"] or state.get("note"))
                and (not app or focus["app"] == app))


def focus_of(gfx, app):
    """Чия картинка на екрані: _GFX, а не FOCUSED_APP — під QAM фокус вводу в Steam (769), а картинка гри,
    і меню Steam і так малюється поверх оверлею. Нема _GFX (старий gamescope) — FOCUSED_APP."""
    return gfx if gfx is not None else app


def _read_focus():
    gfx, app = _card(XEV, ROOT, A_GFX), _card(XEV, ROOT, A_APP)
    return focus_of(gfx if gfx is not False else None, app if app is not False else None)


def on_x(_fd, cond):
    """Події кореня: змінився GAMESCOPE_FOCUSED_APP(_GFX) → перечитати й, якщо треба, сховати/показати панель."""
    if cond & (GLib.IO_HUP | GLib.IO_ERR):
        Gtk.main_quit()                           # gamescope закрився — бекенд перезапустить нас пізніше
        return False
    ev = XEvent()
    while True:
        hit = False
        while X.XPending(XEV):
            X.XNextEvent(XEV, ctypes.byref(ev))
            if ev.type == PROPERTY_NOTIFY and ev.xproperty.atom in (A_GFX, A_APP):
                hit = True
        if not hit:
            return True
        v = _read_focus()                         # відповідь може принести нові події в чергу Xlib — тому цикл
        if v != focus["app"]:
            _refresh(lambda: focus.update(app=v))
            win.queue_draw()


def _sync_opacity():
    want = (OPAQUE if mirror["pb"] is not None else YIELD) if _panel_on() else 0
    now = time.monotonic()
    if want != shown["opacity"]:
        set_card(xid, A_OPACITY, want)                # 0 — gamescope шар не малює і не вибирає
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
    _refresh(lambda: state.update({k: v for k, v in msg.items()
                                   if k in ("title", "lines", "show", "pos", "scale", "note", "app")}))


def _refresh(change):
    """Застосувати зміну стану чи фокуса; якщо панель з'явилась або зникла — підхопити лічильник / сховатись."""
    was = _panel_on()
    change()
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


X.XSelectInput(XEV, ROOT, PROPERTY_CHANGE_MASK)  # фокус — подіями (у грі корінь :0 майже не змінюється: 0 подій за 15 с)
focus["app"] = _read_focus()
GLib.io_add_watch(X.XConnectionNumber(XEV), GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, on_x)
GLib.idle_add(lambda: on_x(None, GLib.IO_IN) and False)   # події, які Xlib уже встиг прочитати в чергу
GLib.io_add_watch(sys.stdin, GLib.IO_IN | GLib.IO_HUP, on_stdin)
GLib.timeout_add(MIRROR_MS, _mirror_tick)
win.show_all()
print(json.dumps({"ready": True, "xid": xid, "display": DISPLAY, "focus": focus["app"]}), flush=True)
Gtk.main()
