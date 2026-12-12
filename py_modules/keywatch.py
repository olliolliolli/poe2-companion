#!/usr/bin/env python3
"""PoE2 Companion · сторож кнопки R4 (окремий процес, лише читання).

Запуск: /usr/bin/python3 -I keywatch.py Pause :0 :1
R4 у розкладці Steam Input PoE2 прив'язано до клавіші Pause (keyboard_key 72). Steam віддає її gamescope, а той —
Xwayland, що має фокус (гра — :1, Steam — :0). Слухаємо XInput2 RawKeyPress/RawKeyRelease на root кожного дисплея:
пасивна підписка, без grab — гра отримує клавішу як завжди, фокус не міняється.
Друкує {"key": "Pause"} на кожне НОВЕ натискання. Номери інших клавіш не друкуються й не зберігаються (приватність).
Окремий процес, бо обробник помилок Xlib робить exit(), коли дисплей зникає, — бекенд перезапустить сторожа.
"""
import ctypes
import ctypes.util
import json
import os
import select
import sys
import time

VP, UL, I, CP = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_char_p
X = XI = None

GENERIC_EVENT = 35
XI_RAW_KEY_PRESS, XI_RAW_KEY_RELEASE = 13, 14
XI_ALL_MASTER_DEVICES = 1
XI_KEY_REPEAT = 1 << 16


class XIEventMask(ctypes.Structure):
    _fields_ = [("deviceid", I), ("mask_len", I), ("mask", ctypes.POINTER(ctypes.c_ubyte))]


class XGenericEventCookie(ctypes.Structure):
    _fields_ = [("type", I), ("serial", UL), ("send_event", I), ("display", VP),
                ("extension", I), ("evtype", I), ("cookie", ctypes.c_uint), ("data", VP)]


class XIRawEvent(ctypes.Structure):              # лише початок структури — до flags
    _fields_ = [("type", I), ("serial", UL), ("send_event", I), ("display", VP), ("extension", I),
                ("evtype", I), ("time", UL), ("deviceid", I), ("sourceid", I), ("detail", I), ("flags", I)]


class XEvent(ctypes.Union):
    _fields_ = [("type", I), ("xcookie", XGenericEventCookie), ("pad", ctypes.c_long * 24)]


def _load():
    global X, XI
    X = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
    XI = ctypes.CDLL(ctypes.util.find_library("Xi") or "libXi.so.6")
    X.XOpenDisplay.restype, X.XOpenDisplay.argtypes = VP, [CP]
    X.XCloseDisplay.argtypes = [VP]
    X.XDefaultRootWindow.restype, X.XDefaultRootWindow.argtypes = UL, [VP]
    X.XQueryExtension.restype = I
    X.XQueryExtension.argtypes = [VP, CP, ctypes.POINTER(I), ctypes.POINTER(I), ctypes.POINTER(I)]
    X.XStringToKeysym.restype, X.XStringToKeysym.argtypes = UL, [CP]
    X.XKeysymToKeycode.restype, X.XKeysymToKeycode.argtypes = ctypes.c_ubyte, [VP, UL]
    X.XFlush.argtypes = [VP]
    X.XPending.restype, X.XPending.argtypes = I, [VP]
    X.XConnectionNumber.restype, X.XConnectionNumber.argtypes = I, [VP]
    X.XNextEvent.argtypes = [VP, ctypes.POINTER(XEvent)]
    X.XGetEventData.restype = I
    X.XGetEventData.argtypes = [VP, ctypes.POINTER(XGenericEventCookie)]
    X.XFreeEventData.argtypes = [VP, ctypes.POINTER(XGenericEventCookie)]
    XI.XIQueryVersion.restype = I
    XI.XIQueryVersion.argtypes = [VP, ctypes.POINTER(I), ctypes.POINTER(I)]
    XI.XISelectEvents.restype = I
    XI.XISelectEvents.argtypes = [VP, UL, ctypes.POINTER(XIEventMask), I]


class Edge:
    """Нове натискання — press, коли клавіша не тримається. Автоповтор і брязкіт (< gap с) відсікаємо.
    Якщо відпускання загубилось (дисплей зник), через stale с без подій клавіша вважається відпущеною."""

    def __init__(self, gap=0.35, stale=2.0):
        self.down, self.t_ev, self.t_fire, self.gap, self.stale = False, -1e9, -1e9, gap, stale

    def press(self, now, repeat=False):
        held = self.down and now - self.t_ev < self.stale
        self.t_ev, self.down = now, True
        if repeat or held or now - self.t_fire < self.gap:
            return False
        self.t_fire = now
        return True

    def release(self, now):
        self.down, self.t_ev = False, now


def open_display(name, keysym):
    dpy = X.XOpenDisplay(name.encode())
    if not dpy:
        return None
    op, evb, errb = I(), I(), I()
    maj, mnr = I(2), I(2)
    code = X.XKeysymToKeycode(dpy, keysym)
    if (not code or not X.XQueryExtension(dpy, b"XInputExtension", ctypes.byref(op), ctypes.byref(evb), ctypes.byref(errb))
            or XI.XIQueryVersion(dpy, ctypes.byref(maj), ctypes.byref(mnr)) != 0 or (maj.value, mnr.value) < (2, 1)):
        X.XCloseDisplay(dpy)                     # raw-події без grab — лише з XI 2.1
        return None
    buf = (ctypes.c_ubyte * 4)()
    for e in (XI_RAW_KEY_PRESS, XI_RAW_KEY_RELEASE):
        buf[e >> 3] |= 1 << (e & 7)
    mask = XIEventMask(XI_ALL_MASTER_DEVICES, len(buf), buf)
    XI.XISelectEvents(dpy, X.XDefaultRootWindow(dpy), ctypes.byref(mask), 1)
    X.XFlush(dpy)
    return {"dpy": dpy, "op": op.value, "code": code, "fd": X.XConnectionNumber(dpy), "name": name}


def main():
    _load()
    name = sys.argv[1] if len(sys.argv) > 1 else "Pause"
    keysym = X.XStringToKeysym(name.encode())
    if not keysym:
        print(json.dumps({"error": f"unknown keysym {name}"}), flush=True)
        return 2
    conns = [c for c in (open_display(d, keysym) for d in (sys.argv[2:] or [":0", ":1"])) if c]
    if not conns:
        print(json.dumps({"error": "no display with XInput 2.1"}), flush=True)
        return 2
    print(json.dumps({"ready": True, "displays": [c["name"] for c in conns]}), flush=True)
    edge, ev = Edge(), XEvent()
    fds = [c["fd"] for c in conns]
    while True:
        if os.getppid() == 1:                    # бекенд помер — і ми
            return 0
        select.select(fds, [], [], 1.5)
        for c in conns:
            dpy = c["dpy"]
            while X.XPending(dpy):
                X.XNextEvent(dpy, ctypes.byref(ev))
                ck = ev.xcookie
                if ev.type != GENERIC_EVENT or ck.extension != c["op"] or not X.XGetEventData(dpy, ctypes.byref(ck)):
                    continue
                try:
                    raw = ctypes.cast(ck.data, ctypes.POINTER(XIRawEvent)).contents
                    if raw.detail != c["code"]:
                        continue
                    now = time.monotonic()
                    if ck.evtype == XI_RAW_KEY_PRESS:
                        if edge.press(now, bool(raw.flags & XI_KEY_REPEAT)):
                            print(json.dumps({"key": name}), flush=True)
                    elif ck.evtype == XI_RAW_KEY_RELEASE:
                        edge.release(now)
                finally:
                    X.XFreeEventData(dpy, ctypes.byref(ck))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
