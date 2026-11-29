"""Shared constants and settings of the window."""
import os

from PyQt6.QtGui import (QIcon)

from vbmacropad.paths import ICON_FILE  # noqa: F401 (used by the window)
from vbmacropad import i18n
from vbmacropad.storage.settings import load_settings, save_setting  # noqa: F401 (used by the window)


APP_ID = "vbestlife-macropad"


ACCEPTED_FILE = os.path.join(i18n.CONF_DIR, "disclaimer-accepted")


AUTOSTART_FILE = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
                              "autostart", APP_ID + ".desktop")


INSTANCE_NAME = f"{APP_ID}-{os.getuid()}"                # local socket for "only one window"


def icon(name):
    return QIcon.fromTheme(name)
