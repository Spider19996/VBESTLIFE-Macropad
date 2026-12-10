"""Main window: program."""
import os
import sys

from PyQt6.QtCore import (Qt)
from PyQt6.QtGui import (QIcon)
from PyQt6.QtWidgets import (QApplication, QMessageBox, QMenu, QSystemTrayIcon)

from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad import i18n
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.gui.common import AUTOSTART_FILE, ICON_FILE, icon, save_setting
from vbmacropad.paths import GUI_SCRIPT
from vbmacropad.storage import layer_names


class Program:
    """Part of the main window."""

    def bind_inputs(self):
        if not kde.available():
            return
        try:
            kde.bind_inputs(self.edit, self.audio_letters_in_use())
        except ValueError as e:                             # no key combination left
            self._set_status(str(e))

    def refresh(self):
        self.bind_inputs()
        self._track_history()
        self.sync_document_views()
        self.mark_active_profile()
        ch = self.changes()
        changed_here = {k for (lay, k) in ch if lay == self.layer}
        self.show_triggers()
        self.pad.show_actions(self.edit[self.layer], changed_here, self.keys_with_extras(self.layer))
        changed_buttons = self.button_changes()
        shown = not self.pad.layer_button.isHidden()
        self.pad.show_layer_button(self.button_edit.get(self.layer), self.layer in changed_buttons,
                                   unavailable=self.custom_firmware is False)
        if self.key == c.BUTTON_KEY and not self.button_edit:
            self.key = 1
        if shown == self.pad.layer_button.isHidden():          # appeared or disappeared: new window height
            self.fit_window()
        self.pad.select(self.key)
        self.editor.is_knob = c.N_BUTTONS < self.key <= c.N_KEYS
        self.editor.knob_button.setVisible(self.editor.is_knob)
        self.editor._fit_fields()
        lights = self.light_changes()
        self.light_tab.show_light(*self.light_edit[self.layer])
        n = self.doc.changes().count()
        self.changes_label.setText(T("{n} ungeschriebene Änderungen").format(n=n) if n else "")
        busy = self.worker is not None
        self.write_btn.setEnabled(bool(n) and not busy and not self.demo)
        self.read_btn.setEnabled(not busy and not self.demo)
        self.layer_box.blockSignals(True)
        for i, layer in enumerate(c.LAYERS):
            self.layer_box.setItemText(i, layer_names.title(layer)
                                       + (" *" if layer in lights or layer in changed_buttons
                                          or any(lay == layer for lay, _ in ch) else ""))
        self.layer_box.setCurrentIndex(self.layer_box.findData(self.layer))
        self.layer_box.blockSignals(False)

    def set_language(self, box, value):
        """Save the language and restart the program (texts are chosen at startup)."""
        old = i18n.saved()
        if value == old:
            return
        if self.dirty() and QMessageBox.question(
                self, T("Makropad"), T("Ungeschriebene Änderungen verwerfen?")) != QMessageBox.StandardButton.Yes:
            box.blockSignals(True)
            box.setCurrentIndex(max(box.findData(old), 0))
            box.blockSignals(False)
            return
        i18n.set_saved(value)
        log.info("Sprache %s, Neustart", value)
        self.restart()

    def restart(self):
        """Replace this process with a new one."""
        if self.events:
            self.events.stop()
        if self.tray:
            self.tray.hide()
        server = getattr(self, "instance_server", None)
        if server:
            server.close()                                 # free the name for the new process
        args = [a for a in sys.argv[1:] if a != "--tray"]
        os.execv(sys.executable, [sys.executable, "-B", GUI_SCRIPT, *args])

    # -- tray and autostart
    def set_tray(self, on):
        save_setting("tray", bool(on))
        if on and not self.tray and QSystemTrayIcon.isSystemTrayAvailable():
            # monochrome Breeze symbol like the other KDE tray icons (the theme recolors it);
            # the colored app icon is only the fallback
            self.tray = QSystemTrayIcon(QIcon.fromTheme("input-keyboard-symbolic", QIcon(ICON_FILE)), self)
            self.tray.setToolTip(T("Makropad"))
            menu = QMenu()
            show = menu.addAction(icon("window"), T("Fenster anzeigen"), self.toggle_window)
            menu.aboutToShow.connect(lambda a=show: a.setText(
                T("Fenster verbergen") if self.isVisible() else T("Fenster anzeigen")))
            menu.addSeparator()
            sub = menu.addMenu(icon("document-multiple"), T("Profile"))
            menu.aboutToShow.connect(lambda m=sub: self.fill_tray_profiles(m))
            self.fill_tray_profiles(sub)
            self.tray_profile_menu = sub
            menu.addSeparator()
            menu.addAction(icon("application-exit"), T("Beenden"), self.quit)
            self.tray.setContextMenu(menu)
            self.tray_menu = menu                       # keep a reference, the tray does not own it
            self.tray.activated.connect(lambda reason: self.toggle_window()
                                        if reason == QSystemTrayIcon.ActivationReason.Trigger else None)
            self.tray.show()
        elif not on and self.tray:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            self.show_window()

    def show_window(self):
        self.show()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()

    def toggle_window(self):
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.show_window()

    def quit(self):
        self.quitting = True
        if self.close():
            QApplication.instance().quit()
        self.quitting = False

    def set_autostart(self, on):
        try:
            if on:
                os.makedirs(os.path.dirname(AUTOSTART_FILE), exist_ok=True)
                with open(AUTOSTART_FILE, "w") as f:
                    f.write("[Desktop Entry]\nType=Application\nName=Macropad\n"
                            f"Exec=python3 -B \"{GUI_SCRIPT}\" --tray\n"
                            "Icon=vbestlife-macropad\nX-GNOME-Autostart-enabled=true\n")
                if not self.tray_box.isChecked():
                    self.tray_box.setChecked(True)            # started in the background = needs the tray
            elif os.path.exists(AUTOSTART_FILE):
                os.remove(AUTOSTART_FILE)
        except OSError as e:
            QMessageBox.warning(self, T("Fehler"), str(e))

    def set_rotation(self, deg):
        self.pad.set_rotation(deg)
        self.light_tab.set_rotation(deg)
        save_setting("rotation", deg)
        self.refresh()
        self.fit_window()
