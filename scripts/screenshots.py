#!/usr/bin/env python3
"""Make the screenshots of the README from sample data, without a macropad and without touching any user
files: everything runs in temporary folders.   python3 scripts/screenshots.py"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TMP = tempfile.mkdtemp(prefix="macropad-shots-")
for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "HOME"):
    os.environ[name] = os.path.join(TMP, name.lower())
    os.makedirs(os.environ[name], mode=0o700)
os.environ.update(QT_QPA_PLATFORM="offscreen", MACROPAD_LANG="en", MACROPAD_SYSFS=os.path.join(TMP, "none"),
                  XDG_CURRENT_DESKTOP="KDE")
os.environ.pop("DBUS_SESSION_BUS_ADDRESS", None)
sys.path.insert(0, ROOT)

from PyQt6.QtGui import QIcon  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
app.setStyle("Breeze")
QIcon.setThemeSearchPaths(["/usr/share/icons", ":/icons"])
QIcon.setThemeName("breeze")
app.setPalette(app.style().standardPalette())

from vbmacropad import core as c  # noqa: E402
from vbmacropad.core import extras  # noqa: E402
from vbmacropad.core.setup import DEVICE_SETTINGS, EFFECT_SETTINGS, Setup  # noqa: E402
from vbmacropad.desktop import kde  # noqa: E402
from vbmacropad.services import profiles  # noqa: E402
from vbmacropad.storage import layer_names  # noqa: E402

kde.available = lambda: True
kde.outputs = lambda: [("speakers", "Speakers"), ("headset", "Headset")]
kde.key_owner = lambda letter: ""
from vbmacropad.gui.window import Window  # noqa: E402

c.config.set_layer_count(9)
keys = {n: [c.Action() for _ in range(c.N_KEYS)] for n in c.LAYERS}
sample = ["keys:ctrl+c", "keys:ctrl+v", "keys:ctrl+z", "keys:ctrl+s", "media:play", "media:next",
          "keys:ctrl+shift+t", "keys:gui+d", "keys:gui+w", "keys:up", "keys:ctrl+f", "keys:gui+l",
          "keys:left", "keys:down", "keys:right", "keys:printscreen",
          "media:prev", "media:play", "media:next", "mouse:wheel-up", "mouse:middle", "mouse:wheel-down",
          "media:vol-down", "media:mute", "media:vol-up"]
for i, text in enumerate(sample):
    keys[1][i] = c.parse_action(text)
settings = {n: 0 for n in DEVICE_SETTINGS + EFFECT_SETTINGS}
colours = [(255, 60, 60), (60, 220, 90), (60, 130, 255), (255, 200, 0),
           (200, 80, 255), (0, 220, 220), (240, 240, 240), (255, 120, 0), (160, 0, 255)]
for layer, rgb in enumerate(colours):
    for i in range(3):
        settings[c.SETTING_LAYER_RGB + 3 * layer + i] = rgb[i]
settings.update({c.LIGHT_NUMBERS["idle"]: 5, c.LIGHT_NUMBERS["bright"]: 80})
rainbow = [(255, 40, 40), (255, 140, 0), (255, 220, 0), (80, 220, 60), (0, 200, 200), (40, 120, 255),
           (140, 80, 255), (255, 60, 180)] * 2
setup = Setup(keys=keys, lights={n: (1, list(rainbow)) for n in c.LAYERS},
              button={n: c.parse_action("layer:next") for n in c.LAYERS}, settings=settings, mask=0b111,
              names={1: "General", 2: "Games", 3: "Work"}, timing=extras.DEFAULT_TIMING,
              extras={(1, 1, "hold", 0): c.parse_action("keys:ctrl+a"),
                      (1, 2, "double", 0): c.parse_action("keys:ctrl+shift+v"),
                      extras.combo_slot(1, 3, 4): c.parse_action("keys:ctrl+shift+s"),
                      (1, 23, "turned", 0): c.parse_action("media:next")},
              options={(1, 10): (extras.REPEAT, 10)})
profiles.save("Work", setup)                       # this one matches what the macropad "has"
for number, name in enumerate(("Games", "Video editing")):
    other = setup.copy()
    other.keys[1][number] = c.parse_action("keys:f13")
    profiles.save(name, other)

window = Window(demo=True)
window.doc.load(setup)
layer_names.shown = setup.names
window.firmware_build = c.LATCH_MIN_BUILD               # new enough for the settings of latching keys
window.apply_firmware(True)
window.light_button.setEnabled(True)
window.light_tab.enable_idle(True)
window.active_layer, window.layer_supported, window.layer_mask = 1, True, 0b111
window.raw = {}
window.rebuild_layer_box()
window.show_names()
window.fill_profiles("Work")
window.event_rules = [{"event": "window", "value": "firefox", "layer": 3},
                      {"event": "fullscreen", "value": "steam", "layer": 2}]
window.refresh_rules()
window.set_key(1)
window.choose_trigger("hold", 0)
window.refresh()
window._set_status("Sample data")
window.fit_window()
window.show()


def shot(widget, name):
    app.processEvents()
    app.processEvents()
    widget.grab().save(os.path.join(ROOT, "docs", "screenshots", name + ".png"))
    print(name)


tree = window.editor.functions.tree
tree.topLevelItem(0).setExpanded(True)
shot(window, "keys")
for name, tab in (("lighting", window.light_tab), ("profiles", window.profile_list.parentWidget()),
                  ("layers", window.layer_hint.parentWidget())):
    window.tabs.setCurrentWidget(tab)
    shot(window, name)
# the Firmware tab: everything done up to "flash", with what a flash prints
from vbmacropad.services import firmware as firmware_service  # noqa: E402
firmware_service.tools_ready = lambda: True
firmware_service.pending = lambda folder=None: []
firmware_service.backup = lambda folder=None, usable=None: os.path.join(ROOT, "firmware", "backups", "sample.bin")
firmware_service.built_image = lambda image=None: (2, 32)
_mtime = os.path.getmtime
os.path.getmtime = lambda path: 1796000000 if path.endswith("sample.bin") else _mtime(path)
window.firmware_tab.output_view.setPlainText(
    "Boot loader: /dev/sg0\nWaiting for [/dev/sg0] try! ok (BD19 UBOOT1.00 1.00)\n"
    "Chip key (burnt into the chip): 9B72\nChip key 9B72: the image fits this chip.\n"
    "Your settings are kept (nothing is written from 90112 on).\nErasing: 100%\nWriting: 100%\nReading: 100%\n"
    "INSTALLED and verified.\nSettings written back (0 values).")
window.tabs.setCurrentWidget(window.firmware_tab)
window.firmware_tab.refresh_state()
shot(window, "firmware")
window.open_gesture_dialog()
window.gesture_dialog.show()
shot(window.gesture_dialog, "gestures")
