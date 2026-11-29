"""Active window (KDE/KWin only) and desktop notifications; used for switching layers by program.

A short KWin script calls a D-Bus method of this program on every window change
(windowActivated(class, full screen)). The program itself does not read any windows; window titles are not
reported.
Based on the same author's R.A.T. DWS tool (GPL-3.0-or-later).
"""
import os, shutil, subprocess, time

from PyQt6.QtCore import QObject, pyqtClassInfo, pyqtSignal, pyqtSlot
from PyQt6.QtDBus import QDBusAbstractAdaptor, QDBusConnection, QDBusInterface

from vbmacropad import log as macropad_log
from vbmacropad.log import log

SERVICE = "org.vbestlifemacropad.App"
PATH = "/App"
SCRIPT_NAME = "vbestlife-macropad-watch"

SCRIPT = f"""
function report(w) {{
    if (!w) return;
    callDBus("{SERVICE}", "{PATH}", "{SERVICE}", "windowActivated", String(w.resourceClass), !!w.fullScreen);
}}
var watched = [];
function activated(w) {{
    if (!w) return;
    if (watched.indexOf(w) < 0 && w.fullScreenChanged) {{         // report entering and leaving full screen
        watched.push(w);
        w.fullScreenChanged.connect(function () {{ if (workspace.activeWindow === w) report(w); }});
    }}
    report(w);
}}
workspace.windowActivated.connect(activated);
activated(workspace.activeWindow);
"""


@pyqtClassInfo("D-Bus Interface", SERVICE)
class _Adaptor(QDBusAbstractAdaptor):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    @pyqtSlot(str, bool)
    def windowActivated(self, window_class, fullscreen):
        self.owner.changed.emit(window_class, fullscreen)


class WindowWatcher(QObject):
    changed = pyqtSignal(str, bool)                      # window class, full screen

    def __init__(self, parent=None):
        super().__init__(parent)
        self._adaptor = _Adaptor(self)
        self.running = False
        self._script = os.path.join(macropad_log.STATE_DIR, "watch.js")

    def start(self):
        """Starts the watching. Returns False if KWin/D-Bus is not available."""
        if self.running:
            return True
        bus = QDBusConnection.sessionBus()
        kwin = QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", bus)
        if not bus.isConnected() or not kwin.isValid() or not bus.registerService(SERVICE):
            log.warning("Fensterüberwachung nicht möglich (KWin nicht erreichbar oder Name vergeben)")
            return False
        bus.registerObject(PATH, self, QDBusConnection.RegisterOption.ExportAdaptors)
        os.makedirs(macropad_log.STATE_DIR, exist_ok=True)
        with open(self._script, "w") as f:
            f.write(SCRIPT)
        kwin.call("unloadScript", SCRIPT_NAME)           # remove leftovers of an earlier run
        args = kwin.call("loadScript", self._script, SCRIPT_NAME).arguments()
        sid = args[0] if args else -1
        if not isinstance(sid, int) or sid < 0:
            log.warning("Fensterüberwachung: KWin-Skript konnte nicht geladen werden")
            bus.unregisterObject(PATH)
            bus.unregisterService(SERVICE)
            return False
        QDBusInterface("org.kde.KWin", f"/Scripting/Script{sid}", "org.kde.kwin.Script", bus).call("run")
        self.running = True
        return True

    def stop(self):
        if not self.running:
            return
        bus = QDBusConnection.sessionBus()
        QDBusInterface("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", bus).call("unloadScript", SCRIPT_NAME)
        bus.unregisterObject(PATH)
        bus.unregisterService(SERVICE)
        self.running = False


_last_note = [None, 0.0]                                 # id and time of the message still on screen


def notify(title, body, ms=2500):
    """Desktop notification via notify-send; a new one replaces the previous one. False if not possible."""
    exe = shutil.which("notify-send")
    if not exe:
        return False
    args = [exe, "-p", "-a", "Macropad", "-i", "vbestlife-macropad", "-t", str(ms)]
    now = time.monotonic()
    if _last_note[0] and now - _last_note[1] < ms / 1000:
        args += ["-r", _last_note[0]]
    try:
        res = subprocess.run(args + [title, body], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("notify-send fehlgeschlagen: %s", e)
        return False
    if res.returncode != 0:
        log.warning("notify-send Fehlercode %s: %s", res.returncode, res.stderr.strip())
        return False
    if res.stdout.strip().isdigit():
        _last_note[:] = [res.stdout.strip(), now]
    return True
