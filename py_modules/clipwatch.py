#!/usr/bin/env python3
"""PoE2 Companion · сторож буфера обміну gamescope (окремий процес, лише читання).

Запуск: /usr/bin/python3 -I clipwatch.py :0
Друкує в stdout один JSON-рядок на кожен скопійований ПРЕДМЕТ PoE2 ({"item": "<текст>"}).
Інший текст із буфера ігнорується й нікуди не пишеться (там можуть бути паролі).
gamescope синхронізує CLIPBOARD між своїми Xwayland (:0 — Steam, :1 — гра), тож читаємо :0.
Окремий процес, бо стандартний обробник помилок Xlib робить exit() — при перезапуску gamescope
він убив би бекенд плагіна; тут помирає лише сторож, бекенд його перезапустить.
"""
import ctypes
import ctypes.util
import hashlib
import json
import os
import select
import sys
import time

X = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
try:
    XF = ctypes.CDLL(ctypes.util.find_library("Xfixes") or "libXfixes.so.3")
except OSError:
    XF = None

VP, UL, L, I, CP = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long, ctypes.c_int, ctypes.c_char_p
X.XOpenDisplay.restype, X.XOpenDisplay.argtypes = VP, [CP]
X.XDefaultRootWindow.restype, X.XDefaultRootWindow.argtypes = UL, [VP]
X.XCreateSimpleWindow.restype = UL
X.XCreateSimpleWindow.argtypes = [VP, UL, I, I, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, UL, UL]
X.XInternAtom.restype, X.XInternAtom.argtypes = UL, [VP, CP, I]
X.XConvertSelection.argtypes = [VP, UL, UL, UL, UL, UL]
X.XFlush.argtypes = [VP]
X.XPending.restype, X.XPending.argtypes = I, [VP]
X.XNextEvent.argtypes = [VP, VP]
X.XConnectionNumber.restype, X.XConnectionNumber.argtypes = I, [VP]
X.XGetWindowProperty.restype = I
X.XGetWindowProperty.argtypes = [VP, UL, UL, L, L, I, UL, ctypes.POINTER(UL), ctypes.POINTER(I),
                                 ctypes.POINTER(UL), ctypes.POINTER(UL), ctypes.POINTER(VP)]
X.XFree.argtypes = [VP]

SELECTION_NOTIFY = 31
MAX_BYTES = 64 << 10


class XEvent(ctypes.Union):
    _fields_ = [("type", I), ("pad", L * 24)]


def main():
    disp = (sys.argv[1] if len(sys.argv) > 1 else ":0").encode()
    dpy = X.XOpenDisplay(disp)
    if not dpy:
        print(json.dumps({"error": "no display"}), flush=True)
        return 2
    root = X.XDefaultRootWindow(dpy)
    win = X.XCreateSimpleWindow(dpy, root, 0, 0, 1, 1, 0, 0, 0)
    clip = X.XInternAtom(dpy, b"CLIPBOARD", 0)
    utf8 = X.XInternAtom(dpy, b"UTF8_STRING", 0)
    prop = X.XInternAtom(dpy, b"P2C_CLIP", 0)
    evb = I(0)
    errb = I(0)
    fixes = False
    if XF is not None:
        XF.XFixesQueryExtension.restype = I
        XF.XFixesQueryExtension.argtypes = [VP, ctypes.POINTER(I), ctypes.POINTER(I)]
        XF.XFixesSelectSelectionInput.argtypes = [VP, UL, UL, UL]
        if XF.XFixesQueryExtension(dpy, ctypes.byref(evb), ctypes.byref(errb)):
            XF.XFixesSelectSelectionInput(dpy, win, clip, 1)       # SetSelectionOwnerNotifyMask
            fixes = True
    fd = X.XConnectionNumber(dpy)
    last = None
    asked = 0.0

    def ask():
        nonlocal asked
        X.XConvertSelection(dpy, clip, utf8, prop, win, 0)
        X.XFlush(dpy)
        asked = time.time()

    print(json.dumps({"ready": True, "fixes": fixes}), flush=True)
    ev = XEvent()
    baseline = True                              # перша відповідь — те, що вже було в буфері
    fresh = False                                # XFixes сказав: буфер щойно змінили (навіть тим самим текстом)
    ask()
    while True:
        if os.getppid() == 1:                    # бекенд помер — і ми
            return 0
        r, _, _ = select.select([fd], [], [], 1.5)
        if not fixes and not r and time.time() - asked > 1.5:
            ask()                                # без XFixes — опитування раз на ~1,5 с
        while X.XPending(dpy):
            X.XNextEvent(dpy, ctypes.byref(ev))
            if fixes and ev.type == evb.value:   # XFixesSelectionNotify: буфер щойно змінився
                fresh = True
                ask()
            elif ev.type == SELECTION_NOTIFY:
                at, af, n, after = UL(), I(), UL(), UL()
                data = VP()
                ok = X.XGetWindowProperty(dpy, win, prop, 0, MAX_BYTES // 4, 1, 0, ctypes.byref(at),
                                          ctypes.byref(af), ctypes.byref(n), ctypes.byref(after),
                                          ctypes.byref(data))
                raw = b""
                if ok == 0 and data.value:
                    raw = ctypes.string_at(data.value, n.value) if af.value == 8 else b""
                    X.XFree(data)
                h = hashlib.sha1(raw).hexdigest()
                if baseline:
                    baseline, last = False, h    # те, що вже лежало в буфері до запуску, — не нове
                    continue
                if h == last and not fresh:
                    continue
                last, fresh = h, False
                txt = raw.decode("utf-8", "replace").replace("\r\n", "\n")
                if txt.startswith("Item Class:"):
                    print(json.dumps({"item": txt[:8000]}), flush=True)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
