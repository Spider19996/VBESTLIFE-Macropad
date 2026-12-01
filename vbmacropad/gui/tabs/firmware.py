"""Tab "Firmware": get the tools, back up the factory firmware, build and flash - without a terminal."""
import datetime
import html
import os
import re

from PyQt6.QtCore import QProcess, Qt, QTimer
from PyQt6.QtGui import QPalette
from PyQt6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
    QVBoxLayout, QWidget)

from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.services import firmware as fw, fwsettings, fwtools
from vbmacropad.gui.common import icon
from vbmacropad.gui.dialogs.basic import PageDialog
from vbmacropad.gui.threads import Worker

PROGRESS = re.compile(r"(Erasing|Writing|Reading):\s+\d{1,2}%")


class Step(QFrame):
    """One step as a card: number or check mark, what it does, how far it is, and its buttons."""

    def __init__(self, number, title, text):
        super().__init__()
        self.number = number
        self.setObjectName("step")
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(12)
        self.badge = QLabel()
        self.badge.setFixedSize(28, 28)
        self.badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        row.addWidget(self.badge)
        column = QVBoxLayout()
        column.setSpacing(1)
        head = QLabel(f"<b>{html.escape(title)}</b>")
        self.status = QLabel()
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(head)
        top.addWidget(self.status)
        top.addStretch()
        column.addLayout(top)
        body = QLabel(text)
        body.setWordWrap(True)
        body.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        column.addWidget(body)
        row.addLayout(column, 1)
        self.buttons = QHBoxLayout()
        row.addLayout(self.buttons)

    def show_state(self, state, status):
        """state: "done", "next" (the one to do now), "open" (possible) or "locked"."""
        done, current = state == "done", state == "next"
        accent = "palette(highlight)"
        self.badge.setText("✓" if done else str(self.number))
        self.badge.setStyleSheet(
            f"border-radius: 14px; font-weight: bold; border: 2px solid {accent if done or current else 'palette(mid)'};"
            + (f"background: {accent}; color: palette(highlighted-text);" if done else ""))
        self.setStyleSheet(f"QFrame#step {{ border: 1px solid {accent if current else 'palette(mid)'};"
                           " border-radius: 6px; }")
        self.status.setText(status)
        self.status.setEnabled(state != "locked")


class FirmwareTab(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.proc = None
        self.output = ""
        self.sources = None
        self.restore_pending = False            # the saved settings still have to be written back
        self._scanner = None                    # thread that checks the backup files
        self.mode = None                        # what the last script did: backup, install or restore
        self.snapshot = None                    # (Setup, backup file) taken before flashing, written back afterwards
        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        note = QLabel(T("Eigene Firmware für mehr Funktionen installieren. Flashen ersetzt die Firmware des "
                        "Makropads und geschieht auf eigene Gefahr: währenddessen nicht abziehen."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.buttons, self.steps = {}, {}
        for number, (key, title, text, buttons) in enumerate((
                ("backup", T("Original-Firmware sichern"),
                 T("Nur Lesen. Ohne diese Sicherung gibt es keinen Weg zurück."),
                 (("import", T("Sicherung wählen …"), self.choose_backup),
                  ("backup", T("Auslesen"), self.make_backup))),
                ("setup", T("Toolchain laden"),
                 T("Nur zum Bauen: lädt die Toolchain des Chipherstellers herunter und prüft sie."),
                 (("sources", T("Quellen …"), self.show_sources),
                  ("files", T("Eigene Dateien …"), self.choose_archives),
                  ("setup", T("Einrichten"), self.get_tools))),
                ("build", T("Firmware bauen"),
                 T("Erstellt auf diesem PC die Firmware, passend zum Chip deines Makropads."),
                 (("build", T("Bauen"), self.build),)),
                ("install", T("Firmware flashen"),
                 T("Schreibt die gebaute Firmware auf das Makropad und prüft sie."),
                 (("install", T("Flashen"), self.install),))), 1):
            step = Step(number, title, text)
            for name, label, action in buttons:
                button = QPushButton(label)
                button.setMinimumWidth(110)
                button.setAutoDefault(False)
                button.clicked.connect(action)
                step.buttons.addWidget(button)
                self.buttons[name] = button
            layout.addWidget(step)
            self.steps[key] = step

        self.output_view = QPlainTextEdit(readOnly=True)
        self.output_view.setPlaceholderText(T("Hier erscheint, was beim Ausführen eines Schritts passiert."))
        layout.addWidget(self.output_view, 1)
        row = QHBoxLayout()
        row.addStretch()
        self.restore_hint = QLabel()                    # why restoring is not possible yet
        self.restore_hint.setForegroundRole(QPalette.ColorRole.PlaceholderText)
        row.addWidget(self.restore_hint)
        restore = QPushButton(icon("edit-undo"), T("Original-Firmware wiederherstellen …"))
        restore.clicked.connect(self.restore)
        row.addWidget(restore)
        self.buttons["restore"] = restore
        layout.addLayout(row)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_state()

    def check_backups(self):
        """Checking a dump takes seconds: in a thread of its own, then the state is drawn again."""
        if self._scanner is not None or not fw.pending():
            return
        self._scanner = Worker(fw.scan)

        def finished(_result, _error):
            scanner, self._scanner = self._scanner, None
            if scanner:
                scanner.wait()
                scanner.deleteLater()
            self.refresh_state()
        self._scanner.done.connect(finished)
        self._scanner.start()

    # -- what is done, what is possible
    def refresh_state(self):
        self.check_backups()
        tools = fw.tools_ready()
        saved = fw.backup()
        built = fw.built_image()
        ready = bool(saved and built)
        done = {"backup": bool(saved), "setup": tools, "build": bool(saved and tools and built), "install": False}
        possible = {"backup": True, "setup": True, "build": bool(saved and tools), "install": ready}
        current = next((key for key in done if not done[key] and possible[key]), None)
        status = {"setup": T("Vollständig") if tools else T("Noch nicht eingerichtet"),
                  "backup": T("Noch nicht gesichert"),
                  "build": T("Firmware {release} (Build {build}) liegt bereit").format(
                      release=built[0], build=built[1]) if built else T("Noch nicht gebaut"),
                  "install": T("Bereit zum Flashen") if ready else ""}
        if saved:
            when = datetime.datetime.fromtimestamp(os.path.getmtime(saved))
            status["backup"] = T("Gesichert am {date}").format(date=f"{when:%d.%m.%Y %H:%M}")
        for key, step in self.steps.items():
            state = "done" if done[key] else "next" if key == current else "open" if possible[key] else "locked"
            step.show_state(state, status[key] if state != "locked" or done[key] else T("Erst die Schritte davor"))
        if fw.pending():                                        # still being checked
            self.steps["backup"].show_state(
                "open" if not saved else "done", status["backup"] if saved else T("Prüfe die vorhandenen Dateien …"))
        self.steps["backup"].setToolTip(saved or "")

        self.restore_hint.setText("" if saved else T("Zum Wiederherstellen in Schritt 1 deine Sicherung wählen."))
        idle = self.proc is None
        enabled = {"setup": not tools, "files": not tools, "sources": True, "backup": True, "import": True,
                   "build": possible["build"], "install": ready, "restore": bool(saved)}
        for key, button in self.buttons.items():
            button.setEnabled(enabled[key] and idle)
            button.setDefault(key == current and idle)          # the system style highlights it
        for key in ("setup", "files"):
            self.buttons[key].setVisible(not tools)             # nothing left to do there

    # -- the steps
    def source_list(self):
        rows = "".join(f"<li>{html.escape(name)}: <a href='{link}'>{link}</a>"
                       f"{' ✓' if ready else ''}</li>" for name, link, ready in fwtools.status())
        return f"<ul>{rows}</ul>"

    def show_sources(self):
        included = "".join(f"<li><a href='{link}'>{link}</a> – kagaimiq, MIT</li>" for link in (
            "https://github.com/kagaimiq/jl-uboot-tool", "https://github.com/kagaimiq/jl-misctools"))
        included += ("<li><a href='https://github.com/Jieli-Tech/fw-AC63_BT_SDK'>https://github.com/Jieli-Tech/"
                     "fw-AC63_BT_SDK</a> – JieLi, " + html.escape(T("die zum Bauen nötigen Dateien (je nach Datei Apache 2.0 "
                                                                       "oder eigene Hinweise im Dateikopf)")) + "</li>")
        page = QLabel(T("Diese Software anderer Anbieter wird gebraucht (✓ = vorhanden):") + self.source_list()
                      + T("Im Programm enthalten:") + f"<ul>{included}</ul>")
        page.setTextFormat(Qt.TextFormat.RichText)
        page.setOpenExternalLinks(True)
        self.sources = PageDialog(self.window, T("Quellen"), page)
        self.sources.open_front()

    def confirm(self, title, text):
        return QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes
                                    | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) \
            == QMessageBox.StandardButton.Yes

    def get_tools(self, _checked=False, local=None):
        missing = fwtools.missing_programs()
        if missing:
            QMessageBox.warning(self, T("Werkzeuge"), T("Bitte zuerst mit der Paketverwaltung installieren: "
                                                        "{names}").format(names=", ".join(missing)))
            return
        text = (T("Folgendes wird heruntergeladen und auf diesem PC ausgeführt. Es stammt von anderen Anbietern. "
                  "Etwa 65 MB Download, nur das zum Bauen Nötige.") + self.source_list() + T("Herunterladen?"))
        if self.confirm(T("Werkzeuge"), text):
            self.start(fw.setup_command(local), T("Alle Werkzeuge sind da."))

    def choose_archives(self):
        local = {}
        for archive in fwtools.ARCHIVES:
            path, _ = QFileDialog.getOpenFileName(
                self, T("{name}: selbst geladene Datei (Abbrechen = herunterladen)").format(name=archive.name),
                os.path.expanduser("~"), "*.tar.xz")
            if path:
                local[archive.name] = path
        if local:
            self.get_tools(local=local)

    def choose_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, T("Sicherung der Original-Firmware"), os.path.expanduser("~"),
                                              "*.bin")
        if not path:
            return
        if not fw.import_backup(path):                  # one file, the user waits for the answer anyway
            QMessageBox.warning(self, T("Sicherung"), T("Das ist keine vollständige Sicherung der "
                                                        "Original-Firmware."))
        self.refresh_state()

    def make_backup(self):
        if not self.installed_or_explain():
            return
        text = T("Die Firmware wird nur gelesen, nichts wird geschrieben. Das System fragt nach dem Passwort. "
                 "Auslesen?")
        if fw.backup():
            text = T("Es gibt schon eine Sicherung der Original-Firmware. Sie bleibt unverändert; gelesen wird der "
                     "jetzige Stand als zusätzliche Datei.") + "\n\n" + text
        if self.confirm(T("Sicherung"), text):
            self.flash("backup", None, None, self.backup_result)

    def backup_result(self, output):
        """What the reading turned out to be: flash.sh files a custom firmware as "other", not as a backup."""
        if "BACKUP OK" in output:
            return T("Original-Firmware gesichert. Eine Kopie gut aufheben und nicht weitergeben.")
        return T("Gelesen und in firmware/backups abgelegt. Das ist keine Original-Firmware, deshalb zählt es nicht "
                 "als Sicherung; deine vorhandene Sicherung ist unverändert.")

    def build(self):
        saved = fw.backup()
        if saved:
            self.start(fw.build_command(saved), T("Gebaut."))

    def install(self):
        if not self.installed_or_explain():
            return
        if fw.backup() and fw.built_image() and self.confirm(
                T("Firmware flashen"), T("Eigene Firmware jetzt flashen? Das Makropad nicht abziehen. Eigene "
                                "Einstellungen werden vorher gesichert und danach zurückgespielt. Nach der "
                                "Original-Firmware sind zunächst alle Tasten unbelegt.")):
            self.background(fwsettings.take, self.snapshot_taken, T("Sichere die Einstellungen des Makropads …"))

    def snapshot_taken(self, result, error):
        """Reading the settings is done: flash, but not before the user knows if they could not be saved."""
        if error:
            if not self.confirm(T("Einstellungen"), T("Die Einstellungen ließen sich nicht sichern:") + f"\n{error}\n\n"
                                + T("Trotzdem flashen? Sie können dabei verloren gehen.")):
                return
        elif result:                                    # None: nothing of ours on the macropad (or none connected)
            self.snapshot = result
            self.output_view.appendPlainText(T("Einstellungen gesichert: {path}").format(path=result[1]))
        self.flash("install", fw.IMAGE, "INSTALLED and verified", T("Geflasht und geprüft."))

    def background(self, work, done, text):
        """Run `work` outside the window thread; done(result, error) runs in it."""
        window = self.window
        if window.worker:
            return
        worker = Worker(work)
        window.worker = worker

        def finished(result, error):
            ended, window.worker = window.worker, None
            if ended:
                ended.wait()
                ended.deleteLater()
            window.busy_bar.hide()
            done(result, error)
        worker.done.connect(finished)
        window._set_status(text)
        window.busy_bar.show()
        worker.start()

    def restore_settings(self):
        """After the restart: write the saved state back, then read the macropad anew."""
        saved, path = self.snapshot
        self.lock_window(True)
        self.output_view.appendPlainText(T("Warte auf das Makropad, dann werden die Einstellungen zurückgespielt …"))
        self.background(lambda: fwsettings.restore(saved), lambda count, error: self.settings_restored(count, error, path),
                        T("Spiele die Einstellungen zurück …"))

    def settings_restored(self, count, error, path):
        self.restore_pending = False
        self.lock_window(False)
        if error:
            self.output_view.appendPlainText(T("Die Einstellungen ließen sich nicht vollständig zurückspielen:")
                                             + f" {error}\n" + T("Die Sicherung liegt hier und lässt sich im Reiter "
                                                                 "„Sicherung“ laden:") + f" {path}")
        else:
            self.snapshot = None
            self.output_view.appendPlainText(T("Einstellungen zurückgespielt ({n} Werte).").format(n=count) if count
                                             else T("Die Einstellungen waren erhalten geblieben."))
        self.window.read()

    def restore(self):
        if not self.installed_or_explain():
            return
        saved = fw.backup()
        if saved and self.confirm(T("Firmware flashen"), T("Original-Firmware aus dieser Sicherung zurückspielen? Es gelten "
                                                  "dann die Einstellungen von damals.") + "\n\n" + saved):
            self.flash("restore", saved, "RESTORED and verified", T("Original-Firmware ist wieder drauf."))

    # -- running the scripts
    def explain_install(self):
        QMessageBox.information(self, T("Flashen"), T("Das Flashen läuft als Root. Aus Sicherheitsgründen startet das "
                                                      "Programm dafür nur eine Kopie der Skripte, die nur Root ändern "
                                                      "kann. Sie muss einmal installiert werden, und erneut, wenn sich "
                                                      "Dateien in firmware/tools oder firmware/vendor ändern. In einem "
                                                      "Terminal im Projektordner:")
                                + "\n\nsudo bash firmware/tools/install_privileged.sh")

    def installed_or_explain(self):
        """Before asking the user anything: can the root part run at all?"""
        if fw.privileged_ready():
            return True
        self.explain_install()
        return False

    def flash(self, mode, image, marker, success):
        window = self.window
        if self.proc or window.worker:
            return
        try:
            command = fw.flash_command(mode, image)
        except fw.NotInstalled:
            self.explain_install()
            return
        window.active_timer.stop()                  # leave the device alone while flash.sh works on it
        if window.events:
            window.events.stop()
            window.events = None
        self.mode = mode
        self.start(command, success, marker, device=True)

    def lock_window(self, busy):
        """While a script runs, nothing else may touch the macropad or restart the program."""
        window = self.window
        window.firmware_busy = busy
        if not busy and window.quit_when_done and not self.restore_pending:
            QTimer.singleShot(0, window.quit)          # the script has ended; a signal had asked to quit
        for index in range(window.tabs.count()):
            if window.tabs.widget(index) is not self:
                window.tabs.setTabEnabled(index, not busy)
        for widget in window.centralWidget().findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if widget is not window.tabs:
                widget.setEnabled(not busy)
        window.statusBar().setEnabled(not busy)

    def start(self, command, success, marker=None, device=False):
        if self.proc:
            return
        self.output = ""
        self.output_view.clear()
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.read_output)
        done = lambda code: self.finished(code, success, marker, device)
        self.proc.finished.connect(lambda code, _status: done(code))
        self.proc.errorOccurred.connect(lambda e: done(-1) if e == QProcess.ProcessError.FailedToStart else None)
        log.info("Firmware: %s", " ".join(command))
        self.lock_window(True)
        self.refresh_state()
        self.output_view.appendPlainText(T("Läuft … Das kann einige Minuten dauern."))
        self.proc.start(command[0], command[1:])

    def read_output(self):
        text = bytes(self.proc.readAllStandardOutput()).decode(errors="replace")
        self.output += text
        for line in re.split(r"[\r\n]+", text):
            if line.strip() and not PROGRESS.match(line.strip()):
                self.output_view.appendPlainText(line)

    def finished(self, code, success, marker, device):
        self.proc.deleteLater()
        self.proc = None
        ok = code == 0 and (marker is None or marker in self.output)
        log.info("Firmware: Ende %s, Erfolg %s", code, ok)
        if ok:
            text = success(self.output) if callable(success) else success
        elif device:
            text = T("Nicht abgeschlossen, Details stehen oben. Reagiert das Makropad nicht mehr, neu einstecken "
                     "(notfalls dabei Taste 1 oben links halten) und den Schritt wiederholen.")
        else:
            text = T("Fehlgeschlagen, Details stehen oben. Ein neuer Versuch macht dort weiter.")
        self.output_view.appendPlainText(text)
        self.restore_pending = bool(ok and device and self.snapshot and self.mode == "install")
        self.lock_window(False)
        self.window.refresh()                       # which actions are possible now
        self.refresh_state()
        if device:
            self.window.last_active, self.window.layer_supported = None, False   # the firmware may differ now
            if self.restore_pending:
                QTimer.singleShot(3000, self.restore_settings)
            else:
                QTimer.singleShot(8000, self.window.read)