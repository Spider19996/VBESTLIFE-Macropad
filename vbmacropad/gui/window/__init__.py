"""The main window; each tab or area lives in its own file."""
import importlib.util
import os

from PyQt6.QtCore import (QTimer)
from PyQt6.QtGui import (QIcon)
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QPushButton, QTabWidget,
    QMessageBox, QProgressBar)

from vbmacropad.storage import layer_names
from vbmacropad.core.setup import Document, Setup
from vbmacropad import i18n
from vbmacropad.services import library as macropad_library
from vbmacropad.gui.dialogs import live as macropad_live
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.common import ICON_FILE, icon, load_settings, save_setting
from vbmacropad.gui.tabs.light import LightTab
from vbmacropad.gui.tabs.firmware import FirmwareTab
from vbmacropad.gui.dialogs.basic import LogDialog, PageDialog, tool_button
from vbmacropad.gui.window.keys_tab import KeysTab
from vbmacropad.gui.window.backup_tab import BackupTab
from vbmacropad.gui.window.settings_info import SettingsInfo
from vbmacropad.gui.window.profile_tab import ProfileTab
from vbmacropad.gui.window.kde_mqtt import KdeMqtt
from vbmacropad.gui.window.history import History
from vbmacropad.gui.window.program import Program
from vbmacropad.gui.window.device_extras import DeviceExtras
from vbmacropad.gui.window.layers_tab import LayersTab
from vbmacropad.gui.window.pc_light import PcLight
from vbmacropad.gui.window.key_actions import KeyActions
from vbmacropad.gui.window.library_tab import LibraryTab
from vbmacropad.gui.window.io import DeviceIO
from vbmacropad.gui.window.files import Files
from vbmacropad.gui.window.gestures import Gestures
from vbmacropad.device import macropad as hw


EXTENSION_DIR = os.path.join(i18n.CONF_DIR, "extensions")


def load_extensions(window):
    """Local add-ons of the user: every *.py there with a function register(window), e.g. to add a tab."""
    try:
        names = sorted(n for n in os.listdir(EXTENSION_DIR) if n.endswith(".py"))
    except OSError:
        return
    for name in names:
        try:
            spec = importlib.util.spec_from_file_location("macropad_ext_" + name[:-3],
                                                          os.path.join(EXTENSION_DIR, name))
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.register(window)
        except Exception:                                   # a broken add-on must not stop the program
            log.exception("Erweiterung %s", name)


class Window(KeysTab, BackupTab, SettingsInfo, ProfileTab, KdeMqtt, History, Program, DeviceExtras, LayersTab,
             KeyActions, LibraryTab, DeviceIO, Files, Gestures, PcLight, QMainWindow):
    def __init__(self, demo=False):
        super().__init__()
        self.setWindowTitle(T("Makropad"))
        self.setWindowIcon(QIcon(ICON_FILE))
        self.demo = demo
        self.device = None                       # {'path', 'events', ...}
        self.info = None                         # (layout, firmware)
        self.doc = Document(Setup(names=layer_names.load()))     # what the macropad has / what is edited
        self.raw = None                          # raw answers of the last read (for backups)
        self.layer = 1
        self.trigger, self.partner = "press", 0   # which function of the selected key is edited
        self.key = 1
        self.seen_windows = []
        self.worker = None
        self.firmware_build = 0                 # internal build number of the custom firmware, 0 = unknown or none
        self.firmware_busy = False              # the firmware tab is running a script
        self.quit_when_done = False             # a signal came while it ran: quit afterwards
        self.events = None
        self.clip = None                         # copied action
        self.log_dialog = None
        self._profile_cache = {}
        hw.set_selected(load_settings().get("device"))
        self.tray = None
        self.quitting = False
        try:
            self.library = macropad_library.load()
        except ValueError as e:
            log.warning("Bibliothek: %s", e)
            self.library = []

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        self.firmware_note = QLabel(T("Hersteller-Firmware erkannt: ausgegraute Funktionen brauchen die "
                                      "Custom-Firmware."))
        self.firmware_note.setWordWrap(True)
        self.firmware_note.hide()
        root.addWidget(self.firmware_note)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._keys_tab(), icon("input-keyboard"), T("Tasten"))
        self.tabs.addTab(self._library_tab(), icon("document-multiple"), T("Bibliothek"))
        self.light_tab = LightTab()
        self.light_tab.set_rotation(self.pad.rotation)
        self.light_tab.changed.connect(self.set_light)
        self.light_tab.all_layers.connect(self.light_to_all)
        self.light_tab.preview.connect(self.preview_light)
        self.light_tab.settings.connect(self.open_fx_dialog)
        # settings stored on the macropad, applied immediately (only shown if the firmware has them)
        self.anim_dialog = None
        self.anim_button = QPushButton(icon("media-playback-start"), T("Startanimation …"))
        self.anim_button.clicked.connect(self.open_anim_dialog)
        self.light_tab.device_row.addWidget(self.anim_button)
        self.anim_button.setEnabled(False)
        self.latch_dialog = None
        self.latch_button = QPushButton(icon("object-locked"), T("Einrastende Tasten …"))
        self.latch_button.setToolTip(T("Wie Tasten mit „Ein/Aus“ leuchten, solange sie eingeschaltet sind."))
        self.latch_button.clicked.connect(self.open_latch_dialog)
        self.light_tab.device_row.addWidget(self.latch_button)
        self.latch_button.setEnabled(False)
        self.live = macropad_live.LiveController(self, load_settings, save_setting)
        self.light_dialog = None
        self.light_button = QPushButton(icon("preferences-desktop-display"), T("Anzeige und Live-Licht …"))
        self.light_button.clicked.connect(self.open_light_dialog)
        self.light_tab.device_row.addWidget(self.light_button)
        self.light_button.setEnabled(False)
        self.light_tab.idle_chosen.connect(self.set_idle)
        self.setup_pc_light()
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self.end_preview)
        self.custom_firmware = None             # None = unknown, False = manufacturer's, True = custom firmware
        self.tabs.addTab(self.light_tab, icon("color-management"), T("Beleuchtung"))
        self.tabs.addTab(self._profile_tab(), icon("document-multiple"), T("Profile"))
        self.tabs.addTab(self._backup_tab(), icon("document-save"), T("Sicherung"))
        self.tabs.addTab(self._layers_tab(), icon("view-list-details"), T("Ebenen"))
        self.firmware_tab = FirmwareTab(self)
        self.tabs.addTab(self.firmware_tab, icon("cpu"), "Firmware")
        load_extensions(self)
        root.addWidget(self.tabs, 1)
        root.addLayout(self._action_bar())              # layer and actions at the bottom
        self.settings_dialog = PageDialog(self, T("Einstellungen"), self._settings())
        self.info_dialog = PageDialog(self, T("Info"), self._info())

        self.statusBar().setSizeGripEnabled(False)
        self.status = QLabel()
        self.statusBar().addWidget(self.status, 1)
        self.busy_bar = QProgressBar()              # runs while the program works with the macropad or KDE
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setMaximumWidth(140)
        self.busy_bar.setMaximumHeight(14)
        self.busy_bar.hide()
        self.statusBar().addWidget(self.busy_bar)
        self.changes_label = QLabel()
        self.test_label = QLabel()
        self.statusBar().addPermanentWidget(self.changes_label)
        self.statusBar().addPermanentWidget(self.test_label)
        for ico, tip, fallback, dlg in (("configure", T("Einstellungen"), "⚙", self.settings_dialog),
                                        ("help-about", T("Info"), "ⓘ", self.info_dialog)):
            b = tool_button(ico, tip, fallback)
            b.setAutoRaise(True)
            b.clicked.connect(lambda _c=False, d=dlg: self.open_info() if d is self.info_dialog else d.open_front())
            self.statusBar().addPermanentWidget(b)
        if self.tray_box.isChecked():
            self.set_tray(True)
        self.refresh()
        self.fit_window()
        if demo:
            self._set_status(T("Ohne Makropad (Demo)"))
        else:
            QTimer.singleShot(0, self.read)

    def fit_window(self):
        """Fixed, compact window size that follows from the content (font and scaling of the system)."""
        self.setMinimumSize(0, 0)
        self.setMaximumSize(16777215, 16777215)
        widget = self.pad.body
        while widget is not None:                      # recompute all sizes from the pad upwards
            if widget.layout():
                widget.layout().invalidate()
                widget.layout().activate()
            widget.updateGeometry()
            widget = widget.parentWidget()
        self.setFixedSize(self.sizeHint())

    def show_log(self, crash=False):
        if self.log_dialog is None:
            self.log_dialog = LogDialog(self)
        self.log_dialog.refresh()
        if crash:
            self.log_dialog.show_crash()
        self.log_dialog.show()
        self.log_dialog.raise_()
        self.log_dialog.activateWindow()

    def closeEvent(self, ev):
        if self.firmware_busy and not (self.tray and self.tray_close_box.isChecked() and not self.quitting):
            self.quitting = False                       # ending now could interrupt flashing
            self.show_window()
            ev.ignore()
            return
        if self.tray and self.tray_close_box.isChecked() and not self.quitting:   # only hide the window
            self.hide()
            ev.ignore()
            return
        if self.dirty() and QMessageBox.question(self, T("Makropad"),
                                                   T("Ungeschriebene Änderungen verwerfen?")) \
                != QMessageBox.StandardButton.Yes:
            ev.ignore()
            return
        if self.events:
            self.events.stop()
        if self.worker:
            self.worker.wait(3000)
        if self.tray:
            self.tray.hide()
        ev.accept()
        QApplication.instance().quit()           # quitOnLastWindowClosed is off because of the tray
