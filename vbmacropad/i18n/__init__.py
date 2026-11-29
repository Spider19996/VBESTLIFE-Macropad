"""Language switching (German / English / system language) for the macropad tool.

Source texts are German. T("Text") returns the English text when the language is "en", otherwise
the text itself. Texts with placeholders: T("Ebene {n}").format(n=1).
The language is read once at startup: environment variable MACROPAD_LANG, otherwise the file
~/.config/vbestlife-macropad/lang ("system", "de" or "en").
"""
import os

CONF_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                        "vbestlife-macropad")
CONF = os.path.join(CONF_DIR, "lang")
CHOICES = ("system", "de", "en")


def saved():
    """Stored choice: 'system', 'de' or 'en'."""
    v = os.environ.get("MACROPAD_LANG", "").strip().lower()
    if v not in CHOICES:
        try:
            with open(CONF) as f:
                v = f.read().strip().lower()
        except OSError:
            v = "system"
    return v if v in CHOICES else "system"


def set_saved(v):
    if v not in CHOICES:
        raise ValueError(v)
    os.makedirs(CONF_DIR, exist_ok=True)
    with open(CONF, "w") as f:
        f.write(v + "\n")


def system_lang():
    """'de' for a German system language, otherwise 'en'."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"):
        val = os.environ.get(var, "")
        if val and val not in ("C", "POSIX"):
            return "de" if val.lower().startswith("de") else "en"
    return "en"


def effective():
    s = saved()
    return system_lang() if s == "system" else s


LANG = effective()
MISSING = set()                       # texts without translation (collected for check_i18n.py)

from vbmacropad.i18n.en import EN


def T(text):
    """Translate a German source text into the active language."""
    if LANG == "en":
        tr = EN.get(text)
        if tr is None:
            MISSING.add(text)
            return text
        return tr
    return text
