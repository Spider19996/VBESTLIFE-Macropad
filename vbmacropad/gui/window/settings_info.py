"""Main window: settings info."""
import os
import platform

from PyQt6.QtCore import (PYQT_VERSION_STR, qVersion, Qt, QTimer)
from PyQt6.QtWidgets import (QTabWidget, QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QPushButton,
    QComboBox, QMessageBox, QFormLayout, QCheckBox, QSystemTrayIcon, QSpinBox)

from vbmacropad.storage import layer_names
from vbmacropad.core.setup import Setup
from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad import i18n
from vbmacropad.services import library as macropad_library
from vbmacropad import log as macropad_log
from vbmacropad.log import log
from vbmacropad.i18n import T
from vbmacropad.gui.common import AUTOSTART_FILE, icon, load_settings, save_setting
from vbmacropad.gui.dialogs.basic import ChangesDialog, hint
from vbmacropad.device import macropad as hw
from vbmacropad.services import backups as bk
from vbmacropad.services import update
from vbmacropad.gui.threads import Worker
from vbmacropad.storage import folders


class SettingsInfo:
    """Part of the main window."""

    update_announced = None                                # each new version is announced once per run

    # -- dialogs behind the two buttons in the status bar
    def _settings(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        box = QGroupBox(T("Sprache"))
        f = QFormLayout(box)
        lang = QComboBox()
        for key, text in (("system", T("System")), ("de", "Deutsch"), ("en", "English")):
            lang.addItem(text, key)
        lang.setCurrentIndex(max(lang.findData(i18n.saved()), 0))
        lang.setToolTip(T("Nach dem Wechsel startet das Fenster neu."))
        lang.activated.connect(lambda _i: self.set_language(lang, lang.currentData()))
        f.addRow(T("Sprache:"), lang)
        lay.addWidget(box)

        box = QGroupBox(T("Anzeige"))
        f = QFormLayout(box)
        orient = QComboBox()
        for deg, text in ((0, T("Regler hinten")), (90, T("Regler rechts")),
                          (180, T("Regler vorne")), (270, T("Regler links"))):
            orient.addItem(text, deg)
        orient.setCurrentIndex(max(orient.findData(self.pad.rotation), 0))
        orient.setToolTip(T("Wie das Makropad auf dem Tisch liegt. Ändert nur die Anzeige."))
        orient.currentIndexChanged.connect(lambda: self.set_rotation(orient.currentData()))
        f.addRow(T("Ausrichtung:"), orient)
        lay.addWidget(box)

        lay.addWidget(self.device_settings())

        box = QGroupBox(T("Sicherungen"))
        f = QFormLayout(box)
        keep = QSpinBox()
        keep.setRange(bk.KEEP_MIN, bk.KEEP_MAX)
        keep.setValue(int(load_settings().get("keep_backups", bk.KEEP_BACKUPS)))
        bk.KEEP_BACKUPS = keep.value()

        def set_keep():
            bk.KEEP_BACKUPS = keep.value()
            save_setting("keep_backups", keep.value())
            bk.prune_backups()
            self.fill_backups()
        keep.editingFinished.connect(set_keep)             # only a finished input deletes old files
        keep.setToolTip(T("Ältere Sicherungen werden automatisch gelöscht. Die Standard-Sicherung (Ausgangszustand) "
                          "bleibt zusätzlich immer erhalten."))
        f.addRow(T("Sicherungen behalten:"), keep)
        f.addRow(hint(T("Dazu kommt immer die Standard-Sicherung (Ausgangszustand).")))
        lay.addWidget(box)

        box = QGroupBox(T("Tray-Symbol"))
        v = QVBoxLayout(box)
        self.tray_box = QCheckBox(T("Tray-Symbol anzeigen"))
        self.tray_close_box = QCheckBox(T("Beim Schließen des Fensters im Tray weiterlaufen"))
        settings = load_settings()
        self.tray_box.setChecked(bool(settings.get("tray", False)))
        self.tray_close_box.setChecked(bool(settings.get("tray_close", True)))
        self.tray_box.setEnabled(QSystemTrayIcon.isSystemTrayAvailable())
        self.tray_close_box.setEnabled(self.tray_box.isChecked())
        self.tray_box.toggled.connect(self.set_tray)
        self.tray_box.toggled.connect(self.tray_close_box.setEnabled)
        self.tray_close_box.toggled.connect(lambda on: save_setting("tray_close", on))
        v.addWidget(self.tray_box)
        v.addWidget(self.tray_close_box)
        auto = QCheckBox(T("Beim Anmelden automatisch starten (minimiert im Tray, falls aktiv)"))
        auto.setChecked(os.path.exists(AUTOSTART_FILE))
        auto.toggled.connect(self.set_autostart)
        v.addWidget(auto)
        lay.addWidget(box)

        if kde.available():
            box = QGroupBox(T("KDE-Eintrag „Makropad“"))
            outer = QVBoxLayout(box)
            row = QHBoxLayout()
            outer.addLayout(row)
            b = QPushButton(icon("view-refresh"), T("In KDE eintragen"))
            b.clicked.connect(lambda: self.sync_kde())
            row.addWidget(b)
            b = QPushButton(icon("edit-delete"), T("Aus KDE entfernen"))
            b.clicked.connect(self.remove_kde)
            row.addWidget(b)
            b = QPushButton(icon("object-locked"), T("Kombinationen sperren …"))
            b.clicked.connect(lambda _c=False: self.edit_locks())
            row.addWidget(b)
            ask = QCheckBox(T("Vor dem Eintragen in KDE nachfragen"))
            ask.setToolTip(T("Zeigt vorher, was in KDE eingetragen wird."))
            ask.setChecked(bool(load_settings().get("kde_confirm", True)))
            ask.toggled.connect(lambda on: save_setting("kde_confirm", on))
            outer.addWidget(ask)
            lay.addWidget(box)

        if kde.available():
            box = QGroupBox(T("Home Assistant"))
            row = QHBoxLayout(box)
            b = QPushButton(icon("network-server"), T("MQTT einrichten …"))
            b.clicked.connect(lambda _c=False: self.edit_mqtt())
            row.addWidget(b)
            lay.addWidget(box)

        lay.addStretch()
        return w

    def _info(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel("VBESTLIFE Macropad for Linux")
        f = title.font()
        f.setBold(True)
        f.setPointSizeF(f.pointSizeF() * 1.2)
        title.setFont(f)
        lay.addWidget(title)
        lay.addWidget(hint(T("Inoffizielles Open-Source-Programm, nicht mit VBESTLIFE verbunden.")))
        self.info_values, self.info_rows = {}, {}
        pages = QTabWidget()

        def page(name, *boxes):
            content = QWidget()
            column = QVBoxLayout(content)
            for box_title, rows in boxes:
                group = QGroupBox(box_title)
                form = QFormLayout(group)
                for key, text in rows:
                    value = QLabel("–")
                    value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                    value.setWordWrap(True)
                    self.info_values[key] = value
                    self.info_rows[key] = form
                    form.addRow(text, value)
                column.addWidget(group)
            column.addStretch()
            pages.addTab(content, name)

        page(T("Makropad"),
             (T("Verbindung"), (("status", T("Status:")), ("path", T("Gerät:")), ("port", T("Anschluss:")),
                                ("usb", T("USB-Kennung:")), ("layout", T("Tasten und Regler:")),
                                ("leds", T("LEDs:")))),
             (T("Firmware und Chip"), (("firmware", T("Firmware:")), ("layers", T("Ebenen:")),
                                       ("chip", T("Chip:")), ("flash", T("Flash:")), ("program", T("Programmgröße:")),
                                       ("ram", T("RAM belegt:")), ("heap", T("Freier Arbeitsspeicher:")),
                                       ("clock", T("Takt:")), ("uptime", T("Läuft seit:")))))
        page(T("Programm"),
             (T("Programm"), (("version", T("Version:")), ("license", T("Lizenz:")),
                              ("session", T("Fenstersystem:")), ("language", T("Sprache:")),
                              ("libraries", T("Bibliotheken:")))),
             (T("Dateien und Ordner"), (("backups", T("Sicherungen:")), ("library", T("Bibliothek:")),
                                        ("logfile", T("Logdatei:")), ("settings", T("Einstellungen:")))))
        lay.addWidget(pages)
        box = QGroupBox(T("Updates"))
        f = QFormLayout(box)
        auto_check = QCheckBox(T("Beim Programmstart nach Updates suchen"))
        auto_check.setToolTip(T("Es wird nur Bescheid gesagt. Installiert wird erst, wenn du zustimmst."))
        every = QSpinBox()
        every.setRange(0, 500)                             # a QTimer cannot wait longer than 24 days
        every.setSuffix(" " + T("Stunden"))
        every.setSpecialValueText(T("nicht wiederholen"))
        hours = self.update_hours()
        auto_check.setChecked(hours >= 0)
        every.setValue(hours if hours >= 0 else 24)
        every.setEnabled(hours >= 0)

        def set_every():
            every.setEnabled(auto_check.isChecked())
            save_setting("update_hours", every.value() if auto_check.isChecked() else -1)
            self.schedule_update_check()
        auto_check.toggled.connect(lambda _on: set_every())
        every.valueChanged.connect(lambda _v: set_every())
        f.addRow(auto_check)
        f.addRow(T("Danach alle:"), every)
        self.update_button = QPushButton(icon("system-software-update"), T("Jetzt suchen"))
        self.update_button.clicked.connect(lambda _c=False: self.check_update())
        f.addRow(self.update_button)
        lay.addWidget(box)
        row = QHBoxLayout()
        b = QPushButton(icon("view-refresh"), T("Aktualisieren"))
        b.clicked.connect(self.fill_info)
        row.addWidget(b)
        b = QPushButton(icon("text-x-log"), "Log …")
        b.clicked.connect(lambda: self.show_log())
        row.addWidget(b)
        b = QPushButton(icon("document-properties"), T("Änderungen am System …"))
        b.clicked.connect(lambda _c=False: self.run_dialog(ChangesDialog(self)))
        row.addWidget(b)
        row.addStretch()
        lay.addLayout(row)
        return w

    # -- update
    def update_hours(self):
        """How often to look for updates: -1 never, 0 only at the start, else also every so many hours."""
        return int(load_settings().get("update_hours", 24))

    def start_update_checks(self):
        """Look once now and then in the chosen interval."""
        self.update_timer = QTimer(self)
        self.update_timer.timeout.connect(self.auto_check_update)
        self.schedule_update_check()
        if self.update_hours() >= 0:
            QTimer.singleShot(3000, self.auto_check_update)

    def schedule_update_check(self):
        timer = getattr(self, "update_timer", None)
        if timer is None:                                  # demo mode never looks by itself
            return
        hours = self.update_hours()
        if hours > 0:
            timer.start(hours * 3600 * 1000)
        else:
            timer.stop()

    def auto_check_update(self):
        """Quiet check: only speaks up if there is a new version. Errors (offline) only go to the log."""
        if not self.update_button.isEnabled():             # a check or an update is already running
            return

        def found(latest, error):
            if error:
                log.info("Update-Suche: %s", error)
            elif latest and latest != self.update_announced:
                self.update_announced = latest
                self.announce_update(latest)
        self._update_work(update.check, found)

    def announce_update(self, latest):
        """With the window in the tray only a notification; a click on it asks."""
        if self.tray and not self.isVisible():
            try:
                self.tray.messageClicked.disconnect()
            except TypeError:                              # nothing was connected yet
                pass
            self.tray.messageClicked.connect(lambda: self.offer_update(latest))
            self.tray.showMessage(T("Makropad"), T("Version {new} ist verfügbar. Hier klicken, um zu "
                                                   "aktualisieren.").format(new=latest))
        else:
            self.offer_update(latest)

    def offer_update(self, latest):
        parent = self.info_dialog if self.info_dialog.isVisible() else self
        if parent is self:
            self.show_window()
        text = T("Version {new} ist verfügbar (installiert: {old}). Jetzt aktualisieren? Das Programm "
                 "startet danach neu.").format(new=latest, old=c.VERSION)
        if self.dirty():
            text += "\n\n" + T("Ungeschriebene Änderungen gehen dabei verloren.")
        if QMessageBox.question(parent, T("Update"), text) == QMessageBox.StandardButton.Yes:
            self.install_update()

    def check_update(self):
        def found(latest, error):
            if error:
                QMessageBox.warning(self.info_dialog, T("Update"), error)
            elif not latest:
                QMessageBox.information(self.info_dialog, T("Update"),
                                        T("Das Programm ist aktuell (Version {v}).").format(v=c.VERSION))
            else:
                self.offer_update(latest)
        self._update_work(update.check, found)

    def install_update(self):
        if self.worker:                                    # never restart while the macropad is written or flashed
            QMessageBox.information(self.info_dialog, T("Update"),
                                    T("Das Makropad ist gerade beschäftigt. Bitte danach noch einmal versuchen."))
            return

        def installed(run_installer, error):
            if error:
                QMessageBox.warning(self.info_dialog, T("Update"), error)
                return
            if run_installer:
                QMessageBox.information(self.info_dialog, T("Update"),
                                        T("Aktualisiert. Bitte einmal ./install.sh im Programmordner ausführen, "
                                          "die Zugriffsregel hat sich geändert."))
            self.restart()
        self.info_dialog.setEnabled(False)
        self.setEnabled(False)                             # nothing may be started during the update
        self._update_work(update.install, installed)

    def _update_work(self, work, done):
        """Run `work` outside the window thread; done(result, error) runs in it."""
        self.update_button.setEnabled(False)
        self.update_worker = Worker(work)

        def finished(result, error):
            self.update_worker.wait()
            self.setEnabled(True)
            self.info_dialog.setEnabled(True)
            self.update_button.setEnabled(True)
            done(result, error)
        self.update_worker.done.connect(finished)
        self.update_worker.start()

    def fill_info(self):
        """Current values of the info window."""
        dev = None if self.demo else hw.find_device()
        connected = bool(dev and self.info)
        values = {"version": c.VERSION, "license": "GPL-3.0-or-later",
                  "session": f"{os.environ.get('XDG_CURRENT_DESKTOP', '?')} "
                             f"({QApplication.platformName()})",
                  "language": {"de": "Deutsch", "en": "English"}.get(i18n.LANG, i18n.LANG),
                  "libraries": f"Python {platform.python_version()}, PyQt {PYQT_VERSION_STR}, Qt {qVersion()}",
                  "status": T("Verbunden") if connected else T("Nicht verbunden"),
                  "path": dev["path"] if dev else "–", "port": dev["port"] if dev else "–",
                  "usb": c.USB_ID,
                  "layout": f"{self.info[0][0]} + {self.info[0][1]}" if connected else "–",
                  "leds": T("{n} Tasten-LEDs (RGB)").format(n=c.N_LEDS),
                  "backups": folders.backup_dir(), "library": macropad_library.path(),
                  "logfile": macropad_log.LOG_FILE, "settings": i18n.CONF_DIR}
        values.update(self.device_info(connected))
        for key, value in self.info_values.items():
            text = values.get(key)
            value.setText(text or "")
            self.info_rows[key].setRowVisible(value, text is not None)    # rows without a value are hidden

    def device_info(self, connected):
        """Rows about firmware and chip. Memory, clock and uptime are only known to the custom firmware."""
        values = {"firmware": "–", "chip": c.CHIP,
                  "flash": T("{n} KiB im Chip").format(n=c.FLASH_SIZE // 1024)}
        if not connected:
            return values

        def read(pad):
            custom = pad.custom_version()
            return custom, pad.layer_info(), pad.system_info() if custom is not None else None
        found = self.with_macropad(read)
        if found is None:
            return values
        custom, layers, system = found
        values["firmware"] = hw.firmware_name(custom, self.info[1])
        values["layers"] = str(layers[1] if layers else c.BASE_LAYERS)
        if system:
            values["program"] = f"{system['program'] / 1024:.1f} KiB"
            if "ram_free" in system:
                used = system["ram_total"] - system["ram_free"]
                values["ram"] = T("{used} von {total} KiB ({percent} %)").format(
                    used=f"{used / 1024:.1f}", total=f"{system['ram_total'] / 1024:.1f}",
                    percent=round(100 * used / max(system["ram_total"], 1)))
                values["heap"] = f"{system['ram_free'] / 1024:.1f} KiB"
            values["clock"] = f"{system['clock'] / 1e6:.0f} MHz"
            hours, rest = divmod(system["uptime"], 3600)
            values["uptime"] = f"{hours} h {rest // 60:02d} min"
        return values

    def open_info(self):
        self.fill_info()
        self.info_dialog.open_front()

    # -- several macropads
    def device_settings(self):
        """Settings box to choose between several connected macropads."""
        box = QGroupBox(T("Makropad"))
        row = QHBoxLayout(box)
        self.device_box = QComboBox()
        self.device_box.setToolTip(T("Bei mehreren Makropads merkt sich die Auswahl den USB-Anschluss."))
        self.device_box.activated.connect(lambda _i: self.choose_device(self.device_box.currentData()))
        row.addWidget(self.device_box, 1)
        b = QPushButton(icon("view-refresh"), T("Neu suchen"))
        b.clicked.connect(lambda: self.fill_devices(rescan=True))
        row.addWidget(b)
        self.fill_devices()
        return box

    def fill_devices(self, rescan=False):
        devices = [] if self.demo else hw.find_devices()
        self.device_box.clear()
        self.device_box.addItem(T("Automatisch (das erste gefundene)"), None)
        for d in devices:
            self.device_box.addItem(d["label"], d["phys"])
        wanted = load_settings().get("device")
        if wanted and self.device_box.findData(wanted) < 0:
            self.device_box.addItem(T("Gemerktes Makropad (nicht angeschlossen)"), wanted)
        self.device_box.setCurrentIndex(max(self.device_box.findData(wanted), 0))
        if rescan:
            self._set_status(T("{n} Makropad(s) gefunden.").format(n=len(devices)))

    def choose_device(self, phys):
        old = load_settings().get("device")
        if phys == old:
            return
        if self.dirty() and QMessageBox.question(
                self, T("Makropad"), T("Ungeschriebene Änderungen verwerfen?")) != QMessageBox.StandardButton.Yes:
            self.fill_devices()
            return
        save_setting("device", phys)
        hw.set_selected(phys)
        if self.events:                                    # listen to the newly chosen macropad
            self.events.stop()
            self.events = None
        self.device = self.raw = self.info = None
        self.doc.load(Setup(names=layer_names.load()))
        self.apply_firmware(None)
        self.editor.load(self.action_at(self.key))
        self.refresh()
        if not self.demo:
            self.read()
