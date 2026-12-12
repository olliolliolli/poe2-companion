"""PoE2 Companion · натискання R3 з віртуального геймпада Steam (лише читання, без захоплення пристрою).

Шлях введення на Legion Go S: inputplumber → hidraw → Steam Input → віртуальний пад Steam
(uinput, vendor 28de, product 11ff) → winebus → PoE2. Користувач deck має до цього пада ACL rw (uaccess),
тож плагін бачить ті самі кнопки, що й гра. Без EVIOCGRAB: гра й далі отримує всі події.
"""
import glob
import os
import struct

EV_KEY = 1
BTN_THUMBR = 318                      # R3 (клік правого стіка)
EVENT = struct.Struct("llHHi")        # struct input_event на x86_64: timeval(16) + type + code + value = 24 Б
STEAM_VID, STEAM_PID = "28de", "11ff"


def find_pads(sysfs="/sys/class/input"):
    """Усі віртуальні пади Steam (номер event змінюється з кожним запуском гри; падів може бути кілька)."""
    out = []
    for d in sorted(glob.glob(os.path.join(sysfs, "event*"))):
        try:
            with open(os.path.join(d, "device", "id", "vendor")) as f:
                vid = f.read().strip().lower()
            with open(os.path.join(d, "device", "id", "product")) as f:
                pid = f.read().strip().lower()
        except OSError:
            continue
        if vid == STEAM_VID and pid == STEAM_PID:
            out.append("/dev/input/" + os.path.basename(d))
    return out


def presses(data, code=BTN_THUMBR):
    """Скільки разів у шматку подій натиснули кнопку (value 1 = натиснута; 2 = автоповтор, 0 = відпущена)."""
    n = 0
    for i in range(0, len(data) - EVENT.size + 1, EVENT.size):
        _s, _us, typ, c, val = EVENT.unpack_from(data, i)
        if typ == EV_KEY and c == code and val == 1:
            n += 1
    return n
