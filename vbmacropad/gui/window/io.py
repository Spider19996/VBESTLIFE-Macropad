"""Main window: io."""
from PyQt6.QtCore import (QTimer)
from PyQt6.QtWidgets import (QMessageBox)

from vbmacropad.storage import layer_names
from vbmacropad.i18n import T
from vbmacropad.gui.threads import Worker
from vbmacropad.device import macropad as hw
from vbmacropad.services import backups as bk


class DeviceIO:
    """Part of the main window."""

    def _set_status(self, text):
        self.status.setText(text)

    # -- device work
    def run(self, fn, done, busy_text):
        self.worker = Worker(fn)
        self.worker.done.connect(lambda res, err: self._finished(done, res, err))
        self._set_status(busy_text)
        if hasattr(self, "busy_bar"):
            self.busy_bar.show()
        self.refresh()
        self.worker.start()

    def _finished(self, done, res, err):
        # The signal arrives while run() is still returning: wait for the thread to end
        # before dropping the last reference, otherwise Qt aborts the program.
        worker, self.worker = self.worker, None
        if worker:
            worker.wait()
            worker.deleteLater()
        if hasattr(self, "busy_bar"):
            self.busy_bar.hide()
        if err:
            self._set_status(T("Fehler") + ": " + err)
            QMessageBox.warning(self, T("Fehler"), err)
        else:
            done(res)
        self.refresh()

    def read(self):
        if self.dirty() and QMessageBox.question(self, T("Makropad"),
                                                   T("Ungeschriebene Änderungen verwerfen?")) \
                != QMessageBox.StandardButton.Yes:
            return

        names = layer_names.load()

        def work():
            dev = hw.find_device()
            if not dev:
                raise hw.DeviceError(T("Kein Makropad gefunden (USB 514c:8850)."))
            with hw.Macropad(dev["path"]) as pad:
                info = pad.query()
                pad.check_supported()
                pad.detect_layers()
                setup, raw = pad.read_setup(names)
                return dev, info, setup, raw, pad.build_number()

        self.run(work, self._read_done, T("Lese …"))

    def _read_done(self, res):
        self.device, self.info, setup, self.raw, build = res
        self.doc.load(setup)
        layer_names.shown = self.doc.edit.names
        self.rebuild_layer_box()
        self.editor.load(self.action_at(self.key))
        self.announce_triggers()
        # once per program start the service is restarted, so that it runs the current version
        self.update_ha_service(restart=not getattr(self, "_service_checked", False))
        self._service_checked = True
        (l1, l2), fw = self.info
        # the custom firmware keeps reporting the manufacturer's number (11) for compatibility: show its own
        firmware = (T("Custom-Firmware (v{build})").format(build=build) if build is not None else
                    T("Hersteller-Firmware (Version {n})").format(n=fw))
        self._set_status(T("Verbunden: {firmware}, Layout {layout}").format(firmware=firmware, layout=f"{l1}+{l2}"))
        self.start_key_test()
        QTimer.singleShot(0, self.query_active)
        QTimer.singleShot(0, self.check_live)

    def write(self):
        if self.resolve_conflicts() is None:                  # the user cancelled
            return
        changes = self.doc.changes()
        if not changes:
            return
        if not changes.for_device():                          # only names: they are kept on the PC
            self._save_names()
            self.doc.stored.names = dict(self.doc.edit.names)
            self.doc.forget_history()
            self._set_status(T("Gespeichert."))
            self.refresh()
            return
        if not self.device:
            return
        raw, info, old = self.raw, self.info, self.doc.stored.copy()
        wanted = self.doc.edit.copy()
        shown_layer = self.layer
        self._light_note = shown_layer if changes.lights else None

        def work():
            backup = bk.auto_backup(raw, info[1], info[0], setup=old)
            with hw.Macropad() as pad:                      # looks the device up again
                pad.query()
                pad.write_setup(changes, show=shown_layer)
                pad.detect_layers()
                setup, new_raw = pad.read_setup(wanted.names)
                return backup, setup, new_raw

        self.run(work, self._write_done, T("Schreibe …"))

    def _save_names(self):
        layer_names.save(self.doc.edit.names)

    def _write_done(self, res):
        _, setup, self.raw = res
        self._save_names()
        self.doc.load(setup)
        layer_names.shown = self.doc.edit.names
        note = getattr(self, "_light_note", None)
        self._set_status(T("Geschrieben. Das Licht zeigt jetzt Ebene {n}; nach dem Umschalten stimmt es wieder.")
                         .format(n=note) if note else T("Geschrieben und geprüft."))
        QTimer.singleShot(0, self.sync_kde)
        QTimer.singleShot(0, self.query_active)
        self.announce_triggers()
        self.update_ha_service()
        self.fill_backups()
