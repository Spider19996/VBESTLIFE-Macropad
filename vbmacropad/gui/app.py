"""Program start."""
import os
import signal
import sys

from PyQt6.QtCore import (QTimer)
from PyQt6.QtNetwork import (QLocalServer, QLocalSocket)
from PyQt6.QtWidgets import (QApplication, QMessageBox)

from vbmacropad.desktop import migrate
from vbmacropad import i18n
from vbmacropad import log as macropad_log
from vbmacropad.i18n import T
from vbmacropad.gui.common import ACCEPTED_FILE, APP_ID, INSTANCE_NAME, load_settings
from vbmacropad.gui.window import Window


def ask_disclaimer():
    """Shown once at the first start."""
    if os.path.exists(ACCEPTED_FILE):
        return True
    box = QMessageBox(QMessageBox.Icon.Warning, T("Benutzung auf eigene Gefahr"),
                      T("Inoffizielles Open-Source-Programm. Es schreibt direkt in das Makropad. Vor jedem "
                        "Schreiben wird eine Sicherung angelegt, die Nutzung erfolgt dennoch auf eigene Gefahr."))
    ok = box.addButton(T("Verstanden"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(T("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is not ok:
        return False
    os.makedirs(i18n.CONF_DIR, exist_ok=True)
    open(ACCEPTED_FILE, "w").close()
    return True


def other_instance_running():
    """True if another window is already open; that window is asked to show itself."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_NAME)
    if sock.waitForConnected(300):
        sock.write(b"show\n")
        sock.waitForBytesWritten(300)
        sock.disconnectFromServer()
        return True
    return False


def listen_for_instances(window):
    """Second starts connect here; the running window then comes to the front."""
    QLocalServer.removeServer(INSTANCE_NAME)               # stale socket after a crash
    server = QLocalServer(window)
    server.listen(INSTANCE_NAME)

    def on_connect():
        conn = server.nextPendingConnection()
        if conn:
            conn.readyRead.connect(lambda: (conn.readAll(), window.show_window()))
    server.newConnection.connect(on_connect)
    return server


def show_crash_report(parent):
    """Offer the crash report when the previous run ended uncleanly."""
    box = QMessageBox(QMessageBox.Icon.Warning, T("Absturzbericht"),
                      T("Das Programm wurde beim letzten Mal nicht sauber beendet. "
                        "Log und Absturzbericht ansehen?"), parent=parent)
    show = box.addButton(T("Ansehen"), QMessageBox.ButtonRole.AcceptRole)
    box.addButton(T("Abbrechen"), QMessageBox.ButtonRole.RejectRole)
    box.exec()
    if box.clickedButton() is show:
        parent.show_log(crash=True)


def main():
    demo = "--demo" in sys.argv
    macropad_log.setup("--debug" in sys.argv or bool(load_settings().get("debug")), track_run=not demo)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName("Macropad")             # title of the tray icon
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)                   # the tray icon keeps the program running
    # SIGTERM / Ctrl+C end the program cleanly (no false crash report at the next start).
    # Python only runs signal handlers between bytecodes, so a timer wakes the interpreter.
    def quit_on_signal(*_args):
        """Not while firmware is being written: ending the program would kill the flash half-way. The window
        then quits as soon as the script is done."""
        window = getattr(app, "main_window", None)
        if window is not None and window.firmware_busy:
            macropad_log.log.warning("Signal während des Firmwareschreibens: Beenden wird nachgeholt.")
            window.quit_when_done = True
        else:
            app.quit()
    signal.signal(signal.SIGTERM, quit_on_signal)
    signal.signal(signal.SIGINT, quit_on_signal)
    wake = QTimer()
    wake.start(500)
    wake.timeout.connect(lambda: None)
    if not demo and other_instance_running():
        return 0
    if not demo and not ask_disclaimer():
        return 0
    if not demo:
        migrate.run()
    w = Window(demo=demo)
    app.main_window = w                                    # the signal handler asks it before quitting
    if not demo:
        w.instance_server = listen_for_instances(w)
        w.start_update_checks()
    if demo and len(sys.argv) > 2 and sys.argv[-1].endswith(".json"):
        w.load_into_window(sys.argv[-1])
    if not ("--tray" in sys.argv and w.tray):
        w.show()
    if macropad_log.previous_crash:
        QTimer.singleShot(500, lambda: show_crash_report(w))
    return app.exec()
