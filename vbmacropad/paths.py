"""Where the start scripts and files are. Menu entry, autostart, KDE and the service point to the scripts."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(ROOT, "bin")
GUI_SCRIPT = os.path.join(BIN, "macropad_gui.py")
KDE_SCRIPT = os.path.join(BIN, "macropad_kde.py")
LISTEN_SCRIPT = os.path.join(BIN, "macropad_listen.py")
BLACKSCREEN_SCRIPT = os.path.join(BIN, "macropad_blackscreen.py")
ICON_FILE = os.path.join(ROOT, "packaging", "vbestlife-macropad.svg")
