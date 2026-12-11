"""Main window: LEDs that follow the PC (in use, screen locked)."""
from PyQt6.QtCore import QSocketNotifier, QTimer

from vbmacropad import core as c
from vbmacropad.desktop import events as macropad_events
from vbmacropad.desktop.idle import IdleWatch
from vbmacropad.i18n import T
from vbmacropad.log import log

EVERY_MS = 2000             # how often the macropad is told
OFF_SECONDS = 10            # "off" runs out by itself, so the LEDs come back if the program ends while locked


class PcLight:
    """Part of the main window."""

    def setup_pc_light(self):
        self.idle_watch = self.idle_notifier = None
        self.leds_locked = False                # the macropad was told to switch off
        self.pc_timer = QTimer(self)
        self.pc_timer.setInterval(EVERY_MS)
        self.pc_timer.timeout.connect(self.pc_tick)
        self.light_tab.pc_chosen.connect(self.update_pc_light)

    def update_pc_light(self):
        """Start or stop watching, after a box was clicked or the firmware is known."""
        usable = not self.demo and self.firmware_build >= c.PC_LIGHT_MIN_BUILD
        tab = self.light_tab
        tab.pc_activity_box.setEnabled(usable)
        tab.lock_off_box.setEnabled(usable)
        activity = usable and tab.pc_activity_box.isChecked()
        tab.blockers_box.setEnabled(activity)
        blockers = tab.blockers_box.isChecked()
        if self.idle_watch and self.idle_watch.blockers != blockers:
            self.stop_idle_watch()
        if activity and not self.idle_watch:
            try:
                self.idle_watch = IdleWatch(blockers=blockers)
            except OSError as e:
                log.warning("PC-Nutzung nicht erkennbar: %s", e)
                self._set_status(T("Die PC-Nutzung lässt sich auf diesem System nicht erkennen."))
            else:
                self.idle_notifier = QSocketNotifier(self.idle_watch.fileno(), QSocketNotifier.Type.Read, self)
                self.idle_notifier.activated.connect(lambda *_: self.read_idle())
        elif not activity:
            self.stop_idle_watch()
        lock = usable and tab.lock_off_box.isChecked()
        if not lock and self.leds_locked and self.with_macropad(lambda p: (p.leds_off(0), True)[1]):
            self.leds_locked = False
        if activity or lock:
            self.pc_timer.start()
        else:
            self.pc_timer.stop()

    def stop_idle_watch(self):
        if self.idle_watch:
            self.idle_notifier.setEnabled(False)
            self.idle_notifier.deleteLater()
            self.idle_watch.close()
            self.idle_watch = self.idle_notifier = None

    def read_idle(self):
        was_idle = self.idle_watch.idle
        try:
            self.idle_watch.read()
        except OSError as e:                    # e.g. the compositor restarted
            log.warning("PC-Nutzung: %s", e)
            self.stop_idle_watch()
            return
        if was_idle and not self.idle_watch.idle:
            self.pc_tick()                      # LEDs on again at once

    def pc_tick(self):
        locked = self.light_tab.lock_off_box.isChecked() and macropad_events.screen_locked()
        if locked:
            if self.with_macropad(lambda p: (p.leds_off(OFF_SECONDS), True)[1]):
                self.leds_locked = True
            return
        unlocked = self.leds_locked
        active = self.idle_watch is not None and not self.idle_watch.idle
        if not (unlocked or active):
            return

        def work(pad):
            if unlocked:
                pad.leds_off(0)
            pad.pc_active()
            return True
        if self.with_macropad(work):
            self.leds_locked = False
