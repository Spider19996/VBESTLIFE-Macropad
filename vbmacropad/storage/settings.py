"""Settings of the window (JSON)."""
import json
import os

from vbmacropad import i18n
from vbmacropad.log import log

SETTINGS_FILE = os.path.join(i18n.CONF_DIR, "settings.json")


def load_settings():
    """Window settings (JSON). Missing or broken file -> defaults."""
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key, value):
    d = load_settings()
    d[key] = value
    try:
        os.makedirs(i18n.CONF_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=1)
    except OSError as e:
        log.warning("Einstellungen nicht gespeichert: %s", e)
