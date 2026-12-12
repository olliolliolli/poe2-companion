"""Локалізація повідомлень бекенду: українська — як у коді, інші мови інтерфейсу Steam — англійська.

Мову надсилає фронтенд (set_lang) і вона зберігається, щоб тости з фонових циклів теж були потрібною мовою.
Ключ — український текст; змінні позначаються {name}: t("Рівень {n}", n=5).
"""
from i18n_en import EN

LANG = "uk"


def set_lang(code):
    global LANG
    LANG = "uk" if str(code or "").lower().startswith("uk") else "en"
    return LANG


def t(s, **kw):
    out = s if LANG == "uk" else EN.get(s, s)
    for k, v in kw.items():
        out = out.replace("{" + k + "}", str(v))
    return out
