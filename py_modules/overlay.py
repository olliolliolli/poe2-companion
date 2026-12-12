#!/usr/bin/python3 -I
"""PoE2 Companion · панель поверх гри (окремий процес, gamescope external overlay на DISPLAY=:0).

Не торкається процесу гри: gamescope лише накладає наше прозоре вікно під час композиції
(так само працює вбудований оверлей продуктивності Steam — mangoapp). Фокус не бере, дотики проходять наскрізь.
gamescope 3.16 малює ОДИН такий шар: з opacity трохи нижче за повну ми поступаємося оверлею
продуктивності Steam, коли він увімкнений.

stdin: по рядку JSON {"title": str, "lines": [str], "show": bool, "pos": "left"|"right", "scale": float}
"""
import json
import os
import subprocess
import sys
import warnings

import gi
warnings.simplefilter("ignore", DeprecationWarning)   # Gdk.Screen.get_width — у GTK3 ще працює
gi.require_version("Gtk", "3.0")
gi.require_version("GdkX11", "3.0")
from gi.repository import Gtk, GLib, GdkX11  # noqa: E402
import cairo  # noqa: E402

OPACITY = 0xFFFFFFFE        # трохи нижче за повну: видимий лічильник Steam (mangoapp) має пріоритет
GOLD = (0.83, 0.68, 0.38)
RED = (0.88, 0.21, 0.17)
BONE = (0.91, 0.86, 0.77)
state = {"title": "", "lines": [], "show": False, "pos": "left", "scale": 1.0, "note": None}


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


def _fit(*_a):
    """gamescope розтягує вікно на екран лише при показі; після перемикання на ТВ — підганяємо самі."""
    win.move(0, 0)
    win.resize(scr.get_width(), scr.get_height())


scr.connect("size-changed", _fit)
_fit()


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


def draw(w, cr):
    cr.set_operator(cairo.OPERATOR_SOURCE)
    cr.set_source_rgba(0, 0, 0, 0)
    cr.paint()
    if not state["show"]:
        return False
    cr.set_operator(cairo.OPERATOR_OVER)
    W, H = w.get_allocated_width(), w.get_allocated_height()
    k = max(0.6, H / 1200.0) * float(state.get("scale") or 1.0)
    if state.get("note"):
        _draw_note(cr, W, H, k, state["note"])
    if state["title"] or state["lines"]:
        _draw_panel(cr, W, H, k)
    return False


VERDICT_RGB = {"good": (0.45, 0.80, 0.40), "no": (0.88, 0.21, 0.17), "ok": (0.83, 0.68, 0.38)}


def _draw_note(cr, W, H, k, note):
    """Результат порівняння (R3) — унизу по центру, над підказками кнопок гри; рамка кольору вердикту."""
    fs, ts, pad, box_w = 19 * k, 22 * k, 13 * k, 640 * k
    lines = [str(x) for x in (note.get("lines") or [])][:3]
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    lh = fs * 1.35
    h = pad * 2 + ts * 1.4 + lh * len(lines)
    x, y = (W - box_w) / 2, H - h - 150 * k
    col = VERDICT_RGB.get(note.get("verdict"), GOLD)
    cr.set_source_rgba(0.07, 0.03, 0.03, 0.9)
    cr.rectangle(x, y, box_w, h)
    cr.fill()
    cr.set_source_rgba(*col, 0.95)
    cr.set_line_width(max(1.5, 2.5 * k))
    cr.rectangle(x + 1, y + 1, box_w - 2, h - 2)
    cr.stroke()
    cr.select_font_face("Serif", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(ts)
    cr.set_source_rgb(*col)
    cr.move_to(x + pad, y + pad + ts)
    cr.show_text(_cut(cr, str(note.get("title") or ""), box_w - 2 * pad))
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    cy = y + pad + ts * 1.4
    for ln in lines:
        cr.set_source_rgb(*BONE)
        cr.move_to(x + pad, cy + fs)
        cr.show_text(_cut(cr, ln, box_w - 2 * pad))
        cy += lh


def _draw_panel(cr, W, H, k):
    fs, ts, pad, box_w = 19 * k, 22 * k, 13 * k, 480 * k
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    rows = []
    for ln in state["lines"][:8]:
        warn = str(ln).startswith(("Нагорода", "Скоро", "Reward", "Soon"))   # золотим (uk/en) — і перенесені частини теж
        for i, part in enumerate(_wrap(cr, str(ln), box_w - 3 * pad)):
            rows.append((("  " + part) if i else part, warn))
    rows = rows[:10]
    lh = fs * 1.35
    h = pad * 2 + (ts * 1.4 if state["title"] else 0) + lh * len(rows)
    x = 16 * k if state["pos"] != "right" else W - box_w - 16 * k
    y = 96 * k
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
        cr.show_text(_cut(cr, state["title"], box_w - 2 * pad))
        cy += ts * 1.4
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(fs)
    for r, warn in rows:
        cr.set_source_rgb(*(GOLD if warn else BONE))
        cr.move_to(x + pad, cy + fs)
        cr.show_text(r)
        cy += lh


win.connect("draw", draw)


def _opacity():
    if not (state["show"] and (state["title"] or state["lines"] or state.get("note"))):
        return 0
    return OPACITY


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
    was = _opacity()
    state.update({k: v for k, v in msg.items() if k in ("title", "lines", "show", "pos", "scale", "note")})
    now = _opacity()
    if now != was:
        xprop(xid, "_NET_WM_WINDOW_OPACITY", now)   # 0 — gamescope шар не малює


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
win.show_all()
print(json.dumps({"ready": True, "xid": xid}), flush=True)
Gtk.main()
