"""Локалізація повідомлень бекенду: українська — як у коді, інші мови інтерфейсу Steam — англійська.

Мову надсилає фронтенд (set_lang) і вона зберігається, щоб тости з фонових циклів теж були потрібною мовою.
Ключ — український текст; змінні позначаються {name}: t("Рівень {n}", n=5).
"""
import re

from i18n_en import EN

_V = re.compile(r"\{(\w+)\}")

LANG = "uk"


def set_lang(code):
    global LANG
    LANG = "uk" if str(code or "").lower().startswith("uk") else "en"
    return LANG


def t(s, **kw):
    out = s if LANG == "uk" else EN.get(s, s)
    if not kw:
        return out
    # один прохід: {x} усередині підставленого значення (назва білда тощо) не замінюється вдруге
    return _V.sub(lambda m: str(kw[m.group(1)]) if m.group(1) in kw else m.group(0), out)
