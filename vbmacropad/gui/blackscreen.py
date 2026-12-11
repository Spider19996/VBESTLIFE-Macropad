"""The black screen window: black full screen on a monitor (for OLED), started by a key.

Started again for a monitor that is already black, it closes that one instead. Runs as its own process
(bin/macropad_blackscreen.py); one window per monitor at most.
"""
import argparse, fcntl, os, signal, socket, subprocess, sys, tempfile

from PyQt6.QtCore import QEventLoop, QObject, QPoint, QSocketNotifier, Qt, QTimer, pyqtClassInfo, pyqtSlot
from PyQt6.QtDBus import QDBusConnection
from PyQt6.QtWidgets import QApplication, QWidget

from vbmacropad import log as macropad_log
from vbmacropad.desktop import blackscreen_common as common
from vbmacropad.log import log

# keys that never close the window: the macropad sends Ctrl+Alt+Meta+letter
MODIFIER_KEYS = {Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta, Qt.Key.Key_Super_L,
                 Qt.Key.Key_Super_R, Qt.Key.Key_Hyper_L, Qt.Key.Key_Hyper_R, Qt.Key.Key_Shift,
                 Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock, Qt.Key.Key_Mode_switch}
HELD = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier
KWIN_SCRIPT = "vbestlife-blackscreen"
DBUS_IFACE = "org.vbestlife.macropad.blackscreen"
LOCKS = []                                      # lock files of our monitors: open while we run


@pyqtClassInfo("D-Bus Interface", DBUS_IFACE)
class _PointerAnswer(QObject):
    """Receives the mouse position from the KWin script."""
    def __init__(self, loop):
        super().__init__()
        self.loop, self.pos = loop, None

    @pyqtSlot(int, int)
    def Pos(self, x, y):  # noqa: N802 (D-Bus method name)
        self.pos = QPoint(x, y)
        self.loop.quit()


def pointer_position():
    """Where the mouse is, or None. Under Wayland only KWin knows: a one-line KWin script reports it."""
    bus = QDBusConnection.sessionBus()
    loop = QEventLoop()
    answer = _PointerAnswer(loop)
    if not bus.registerObject("/", answer, QDBusConnection.RegisterOption.ExportAllSlots):
        return None
    script = None
    scripting = ["qdbus6", "org.kde.KWin", "/Scripting"]
    try:
        # KWin answers to this process's own unique bus name, so an open black screen cannot catch it
        fd, script = tempfile.mkstemp(suffix=".js")
        with os.fdopen(fd, "w") as f:
            f.write(f'callDBus("{bus.baseService()}","/","{DBUS_IFACE}","Pos",'
                    'Math.round(workspace.cursorPos.x),Math.round(workspace.cursorPos.y));')
        subprocess.run(scripting + ["org.kde.kwin.Scripting.unloadScript", KWIN_SCRIPT], capture_output=True)
        subprocess.run(scripting + ["org.kde.kwin.Scripting.loadScript", script, KWIN_SCRIPT],
                       capture_output=True, check=True)
        subprocess.run(scripting + ["org.kde.kwin.Scripting.start"], capture_output=True, check=True)
        if answer.pos is None:
            QTimer.singleShot(1500, loop.quit)
            loop.exec()
        subprocess.run(scripting + ["org.kde.kwin.Scripting.unloadScript", KWIN_SCRIPT], capture_output=True)
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("Schwarzer Bildschirm: keine Mausposition von KWin: %s", e)
    finally:
        bus.unregisterObject("/")
        if script:
            os.unlink(script)
    return answer.pos


def monitor_label(screen):
    return f"{screen.manufacturer()} {screen.model()}"


def monitor_key(screen):
    g = screen.geometry()
    return f"{monitor_label(screen)}_{g.width()}x{g.height()}+{g.x()}+{g.y()}"


def resolve_monitors(app, specs, use_all):
    """The screens to use, each once."""
    screens = app.screens()
    if use_all:
        return list(screens)
    chosen = []
    if not specs:                                       # default: the monitor with the mouse
        pos = pointer_position()
        here = app.screenAt(pos) if pos is not None else None
        chosen.append(here or app.primaryScreen())
    for spec in specs or []:
        found = screens[int(spec)] if spec.isdigit() and int(spec) < len(screens) else next(
            (s for s in screens if spec.lower() in monitor_label(s).lower()), None)
        if found is None:
            print(f"Monitor '{spec}' not found.", file=sys.stderr)
        elif found not in chosen:
            chosen.append(found)
    return chosen


def lock_monitor(screen):
    """One window per monitor. 0 = locked for this process, else the PID of the one that is open there."""
    got = common.take(common.lock_path(monitor_key(screen)), monitor_label(screen))
    if isinstance(got, tuple):
        return got[0] or -1
    LOCKS.append(got)
    return 0


class BlackScreen(QWidget):
    def __init__(self, screen, hide_ms):
        super().__init__(None, Qt.WindowType.FramelessWindowHint)
        self.setStyleSheet("background-color: black")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setMouseTracking(True)
        self.setWindowTitle("Makropad: schwarzer Bildschirm")
        self.setGeometry(screen.geometry())
        self.create()
        self.windowHandle().setScreen(screen)           # Wayland: full screen on this output
        self.hide_timer = QTimer(self, singleShot=True, interval=hide_ms)
        self.hide_timer.timeout.connect(lambda: self.setCursor(Qt.CursorShape.BlankCursor))
        self.hide_timer.start()

    def mouseMoveEvent(self, event):  # noqa: N802
        self.unsetCursor()                              # show the pointer again
        self.hide_timer.start()

    def keyPressEvent(self, event):  # noqa: N802
        # The keys of the macropad's own shortcut must not close the window, or the toggle would find
        # nothing to close and open a new one.
        if event.key() in MODIFIER_KEYS or event.modifiers() & HELD:
            return
        log.debug("Schwarzer Bildschirm: Taste %s schließt", event.key())
        QApplication.quit()

    def mousePressEvent(self, event):  # noqa: N802
        log.debug("Schwarzer Bildschirm: Mausklick schließt")
        QApplication.quit()


def quit_on_signals(app):
    """Ctrl+C, and SIGTERM from the next start, end the event loop (Python signals need a wake-up)."""
    reader, writer = socket.socketpair()
    writer.setblocking(False)
    signal.set_wakeup_fd(writer.fileno())
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: app.quit())
    notifier = QSocketNotifier(reader.fileno(), QSocketNotifier.Type.Read, app)
    notifier.activated.connect(lambda *_: reader.recv(64))
    app._signal_sockets = (reader, writer, notifier)    # keep them alive


def main(argv=None):
    parser = argparse.ArgumentParser(description="Black full-screen window; started again, it closes")
    parser.add_argument("-m", "--monitor", action="append",
                        help="monitor number or part of its name, can be repeated (default: the one with the mouse)")
    parser.add_argument("-a", "--all", action="store_true", help="every monitor")
    parser.add_argument("-l", "--list", action="store_true", help="list the monitors and quit")
    parser.add_argument("-d", "--delay", type=float, default=common.DELAY[2],
                        help="seconds until the mouse pointer hides (default: %(default)s)")
    args = parser.parse_args(argv)
    macropad_log.setup()
    app = QApplication(sys.argv[:1])
    if args.list:
        for i, s in enumerate(app.screens()):
            g = s.geometry()
            print(f"{i}: {monitor_label(s)} ({g.width()}x{g.height()}+{g.x()}+{g.y()})")
        return 0
    quit_on_signals(app)

    # Starts run one after another: a second key press right after the first must find the window
    # of the first (and close it) instead of racing it and opening another one.
    startup = open(common.lock_path("start"), "a+")
    fcntl.flock(startup, fcntl.LOCK_EX)
    screens = resolve_monitors(app, args.monitor, args.all)
    if not screens:
        return 1
    # toggle: if one of these monitors is black already, close it there and open nothing
    holders = {pid for pid in (lock_monitor(s) for s in screens) if pid}
    if holders:
        log.debug("Schwarzer Bildschirm: schließe %s", sorted(holders))
        for pid in holders - {-1}:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        return 0
    log.debug("Schwarzer Bildschirm: öffne auf %s", [s.name() for s in screens])
    windows = [BlackScreen(s, int(args.delay * 1000)) for s in screens]
    for w in windows:
        w.showFullScreen()
    startup.close()                                     # the next start may look now
    return app.exec()
