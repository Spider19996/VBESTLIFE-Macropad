"""Background threads."""
from PyQt6.QtCore import (QThread, pyqtSignal)

from vbmacropad.log import log
from vbmacropad.device import macropad as hw


# ---------------------------------------------------------------- background work
class Worker(QThread):
    """Runs one device function outside the GUI thread."""
    done = pyqtSignal(object, object)                              # result, error text

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.done.emit(self.fn(), None)
        except Exception as e:                                     # shown to the user, also logged
            log.exception("Fehler")
            self.done.emit(None, str(e))


class EventThread(QThread):
    """Reads the key presses of the macropad (key test)."""
    pressed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path
        self.running = True

    def run(self):
        try:
            lst = hw.EventListener(self.path)
        except OSError:
            return
        try:
            while self.running:
                r = lst.read(0.3)
                if r:
                    text = hw.describe_event(r)
                    if text:
                        self.pressed.emit(text)
        except OSError as e:                               # macropad unplugged
            log.info("Tastentest beendet: %s", e)
        finally:
            lst.close()

    def stop(self):
        self.running = False
        self.wait(1000)
