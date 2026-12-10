"""Small background service for the Home Assistant keys (no Qt).

KDE shortcuts only tell when a key goes down. To tell click, double click, hold and release
apart, this service reads the key reports of the macropad itself (no other keyboard is opened). It only
reacts to the key combinations that are assigned to Home Assistant and ignores everything else.
It runs as a systemd user service, only while Home Assistant keys are assigned.

    macropad_listen.py run       what the service does
    macropad_listen.py remove    stop the service and delete its unit file
"""
import os, queue, subprocess, sys, threading, time

from vbmacropad import paths
from vbmacropad.homeassistant.lock import take_lock
from vbmacropad.homeassistant import bridge as macropad_bridge
from vbmacropad import core as c
from vbmacropad.desktop import kde
from vbmacropad import log as macropad_log
from vbmacropad.homeassistant import mqtt
from vbmacropad.log import log
from vbmacropad.device import macropad as hw

UNIT = "vbestlife-macropad-ha.service"
UNIT_DIR = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "systemd", "user")
UNIT_FILE = os.path.join(UNIT_DIR, UNIT)
SCRIPT = paths.LISTEN_SCRIPT
RETRY = 2.0                                             # seconds between looking for the macropad


# ---------------------------------------------------------------- what was done with a key
class Gestures:
    """Turns "down" and "up" of keys into click, double_click, hold and release.

    Every gesture ends with exactly one release, and it always comes after the event it belongs to:
    click, release  /  double_click, release  /  hold, release.
    A single click is only certain once no second one followed within `double` seconds, so its release
    waits with it. With double = 0, and for the keys in `single`, there is no double click and both are
    reported at once."""

    def __init__(self, long=0.6, double=0.35):
        self.long, self.double = long, double
        self.held = {}                  # key -> [time of going down, hold reported or part of a double click]
        self.waiting = {}               # key -> time at which a single click becomes certain
        self.single = set()             # keys whose double click is switched off

    @staticmethod
    def _click(key):
        return [(key, "click"), (key, "release")]

    def down(self, key, now):
        out = []
        second = False
        if key in self.waiting:
            second = now <= self.waiting.pop(key)
            out = [(key, "double_click")] if second else self._click(key)
        self.held[key] = [now, second]
        return out

    def up(self, key, now):
        if key not in self.held:
            return []
        since, done = self.held.pop(key)
        if done:
            return [(key, "release")]
        if now - since >= self.long:                        # held long, but tick() did not get to it
            return [(key, "hold"), (key, "release")]
        if self.double > 0 and key not in self.single:
            self.waiting[key] = now + self.double
            return []
        return self._click(key)

    def tick(self, now):
        out = []
        for key, state in self.held.items():
            if not state[1] and now - state[0] >= self.long:
                state[1] = True
                out.append((key, "hold"))
        for key in [k for k, until in self.waiting.items() if now > until]:
            del self.waiting[key]
            out += self._click(key)
        return out

    def busy(self):
        return bool(self.held or self.waiting)


def keys_of_report(report):
    """The reserved letters that are down according to a keyboard report; None for other reports."""
    if len(report) < 4 or report[0] not in (1, 4):
        return None
    mods = {name for i, name in enumerate(("ctrl", "shift", "alt", "gui")) if report[1] & (1 << i)}
    if mods != set(kde.MODS):
        return set()
    names = (c.KEY_NAME.get(usage, "") for usage in report[3:] if usage)
    return {n for n in names if len(n) == 1 and n in kde.LETTERS}


class Listener:
    def __init__(self, send):
        self.send = send                # send(trigger name, event)
        self.gestures = Gestures()
        self.down = {}                  # letter -> trigger name
        self.table = {}
        self.press_keys = set()         # keys that also report the moment they go down
        self.exposed = set()            # keys shown in Home Assistant without being assigned to it
        self.muted = {}                 # key -> events that are switched off

    def configure(self):
        cfg = mqtt.load_config()
        self.gestures.long, self.gestures.double = cfg["long_ms"] / 1000, cfg["double_ms"] / 1000
        self.press_keys = set(cfg["press_keys"])
        self.muted = cfg["muted_events"]
        self.gestures.single = {name for name, off in self.muted.items() if "double_click" in off}
        self.exposed = set(mqtt.exposed_names(cfg))
        self.table = {letter: e["value"] for letter, e in kde.load().items()
                      if e["target"] == kde.LAUNCH and e["op"] == "mqtt"}

    def report(self, data, now):
        letters = keys_of_report(data)
        if letters is None:
            return
        for letter in [x for x in self.down if x not in letters]:
            name = self.down.pop(letter)
            if not mqtt.is_turn(name):
                self.emit(self.gestures.up(name, now))
        for letter in sorted(letters - set(self.down)):
            self.configure()                                # the assignment may have changed just now
            name = self.table.get(letter)
            if not name:
                continue
            self.down[letter] = name
            if mqtt.is_turn(name):                          # turning a knob cannot be held or doubled
                self.send(name, "click")
            else:
                self.tick(now)                              # an earlier gesture is finished first
                if name in self.press_keys:
                    self.send(name, "press")
                self.emit(self.gestures.down(name, now))

    def direct(self, name, pressed, now):
        """A key the firmware reported, for keys shown in Home Assistant without being assigned to it."""
        if name is None:
            self.tick(now)
            return
        self.configure()
        if name in self.table.values() or name not in self.exposed:
            return                                          # assigned keys arrive as their key combination
        if mqtt.is_turn(name):
            if pressed:
                self.send(name, "click")
            return
        if pressed:
            self.tick(now)
            if name in self.press_keys:
                self.send(name, "press")
            self.emit(self.gestures.down(name, now))
        else:
            self.emit(self.gestures.up(name, now))

    def tick(self, now):
        self.emit(self.gestures.tick(now))

    def emit(self, events):
        for name, event in events:
            if event not in self.muted.get(name, []):
                self.send(name, event)


def _sender(jobs):
    """Sends one after the other, so that the order stays and reading never waits for the network."""
    while True:
        name, event = jobs.get()
        try:
            mqtt.fire(name, event)
        except OSError as e:
            log.error("MQTT: %s", e)
            try:
                kde._osd("showText", "ss", "dialog-warning", f"Home Assistant: {e}")
            except (OSError, subprocess.SubprocessError):
                pass


def _state(fd, text):
    os.ftruncate(fd, 0)
    os.pwrite(fd, text.encode(), 0)


def run():
    fd = take_lock()
    if fd is None:
        raise SystemExit("already running")
    _state(fd, "waiting")
    jobs = queue.Queue()
    threading.Thread(target=_sender, args=(jobs,), daemon=True).start()
    listener = Listener(lambda name, event: jobs.put((name, event)))
    # lasting connection: LEDs as lights and keys reported by the firmware (own thread, own gesture state)
    direct = Listener(lambda name, event: jobs.put((name, event)))
    direct.configure()
    bridge = macropad_bridge.Bridge(lambda name, pressed: direct.direct(name, pressed, time.monotonic()))
    threading.Thread(target=bridge.run, daemon=True).start()
    path = None
    while True:
        found = [d["events"] for d in hw.find_devices() if d.get("events")]
        try:
            source = hw.EventListener(found[0]) if found else None
        except OSError:
            source = None
        if source is None:
            time.sleep(RETRY)
            continue
        if path != found[0]:
            path = found[0]
            log.info("Home-Assistant-Dienst liest %s", path)
        _state(fd, "open")
        try:
            while True:
                data = source.read(0.02 if listener.gestures.busy() else 1.0)
                now = time.monotonic()
                if data:
                    listener.report(data, now)
                listener.tick(now)
        except OSError as e:                                # unplugged
            log.info("Home-Assistant-Dienst: %s", e)
        finally:
            _state(fd, "waiting")
            source.close()
            listener.down.clear()
            listener.gestures.held.clear()
            listener.gestures.waiting.clear()
        path = None
        time.sleep(RETRY)


# ---------------------------------------------------------------- the service
def unit_text():
    return ("[Unit]\nDescription=VBESTLIFE macropad: Home Assistant keys\n\n"
            f'[Service]\nExecStart="{sys.executable}" -B "{SCRIPT}" run\nRestart=on-failure\nRestartSec=5\n\n'
            "[Install]\nWantedBy=default.target\n")


def _systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=20,
                          check=True).stdout


def installed():
    return os.path.exists(UNIT_FILE)


def set_service(needed, restart=False):
    """Install and start the service while it is needed, remove it otherwise. Returns True if changed."""
    if not needed:
        if not installed():
            return False
        remove()
        return True
    try:
        with open(UNIT_FILE, encoding="utf-8") as f:
            current = f.read()
    except OSError:
        current = None
    changed = current != unit_text()
    if changed:
        os.makedirs(UNIT_DIR, exist_ok=True)
        with open(UNIT_FILE, "w", encoding="utf-8") as f:
            f.write(unit_text())
        _systemctl("daemon-reload")
    _systemctl("enable", UNIT)
    _systemctl("restart" if changed or restart else "start", UNIT)
    if changed:
        log.info("Home-Assistant-Dienst eingerichtet")
    return changed


def remove():
    if not installed():
        return
    try:
        _systemctl("disable", "--now", UNIT)
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("Dienst beenden: %s", e)
    os.remove(UNIT_FILE)
    _systemctl("daemon-reload")
    log.info("Home-Assistant-Dienst entfernt")


def main():
    macropad_log.setup()
    if sys.argv[1:] == ["run"]:
        run()
    elif sys.argv[1:] == ["remove"]:
        remove()
    else:
        sys.exit(__doc__)
