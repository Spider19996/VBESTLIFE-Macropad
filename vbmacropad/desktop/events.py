"""Switch layers on events (no Qt): detection of the events and the rules that decide the layer.

A rule is {"event": name, "value": text, "layer": 1..9}. The first rule of the list whose event is
happening wins. When no rule applies any more, the macropad goes back to the layer it had before (or to a
fixed default layer). The layer is only switched when the winning rule changes, so switching by hand stays
in effect until something happens again.
"""
import glob, json, os, re, subprocess, time

# name -> (label, what the optional or required value means, value required?)
EVENTS = {
    "window": ("Programm im Vordergrund", "Teil der Fensterklasse, z. B. firefox", True),
    "fullscreen": ("Vollbild-Anwendung", "nur dieses Programm (leer = jedes)", False),
    "mic_used": ("Mikrofon wird benutzt", "nur von diesem Programm (leer = jedes)", False),
    "mic_muted": ("Mikrofon ist stumm", "", False),
    "audio": ("Ton wird abgespielt", "nur von diesem Programm (leer = jedes)", False),
    "camera": ("Kamera wird benutzt", "", False),
    "process": ("Programm läuft (auch im Hintergrund)", "Name des Programms, z. B. obs", True),
    "locked": ("Bildschirm ist gesperrt", "", False),
    "time": ("Uhrzeit", "von-bis, z. B. 22:00-06:00", True),
}
# streams that only measure levels (volume meters of the desktop), not a real use of the microphone
METERS = ("peak detect", "peak-detect", "pavucontrol", "plasma-pa", "kmix")


def _run(*args):
    try:
        env = {**os.environ, "LC_ALL": "C"}
        return subprocess.run(list(args), capture_output=True, text=True, timeout=2, env=env).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def _streams(kind):
    try:
        data = json.loads(_run("pactl", "-f", "json", "list", kind) or "[]")
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def _names(stream):
    p = stream.get("properties") or {}
    return " ".join(str(p.get(k, "")) for k in ("application.name", "application.process.binary", "application.id",
                                                  "node.name", "media.name")).lower()


def active_streams(streams, meters=False):
    """Names of the programs whose stream is really running (not paused, not a level meter)."""
    out = []
    for s in streams:
        p = s.get("properties") or {}
        names = _names(s)
        if s.get("corked") or str(p.get("stream.monitor", "")).lower() == "true" \
                or str(p.get("stream.capture.sink", "")).lower() == "true":
            continue
        if not meters and any(m in names for m in METERS):
            continue
        out.append(names)
    return out


def camera_used(proc="/proc"):
    """True if a process of this user has a camera open (or PipeWire streams from one)."""
    for fd in glob.iglob(os.path.join(proc, "[0-9]*", "fd", "*")):
        try:
            if os.readlink(fd).startswith("/dev/video"):
                return True
        except OSError:
            continue
    return False


def process_names(proc="/proc"):
    names = set()
    for path in glob.iglob(os.path.join(proc, "[0-9]*", "cmdline")):
        try:
            with open(path, "rb") as f:
                first = f.read(512).split(b"\0")[0]
        except OSError:
            continue
        if first:
            names.add(os.path.basename(first.decode(errors="replace")).lower())
    return names


def screen_locked():
    return _run("busctl", "--user", "call", "org.freedesktop.ScreenSaver", "/ScreenSaver",
                "org.freedesktop.ScreenSaver", "GetActive").strip().endswith("true")


def time_range(text):
    """"22:00-06:00" -> (minutes from, minutes to), or None."""
    m = re.fullmatch(r"\s*(\d{1,2})(?::(\d\d))?\s*-\s*(\d{1,2})(?::(\d\d))?\s*", text or "")
    if not m:
        return None
    h1, m1, h2, m2 = int(m[1]), int(m[2] or 0), int(m[3]), int(m[4] or 0)
    if h1 > 24 or h2 > 24 or m1 > 59 or m2 > 59:
        return None
    return h1 * 60 + m1, h2 * 60 + m2


def in_time(span, minute):
    start, end = span
    return start <= minute < end if start <= end else minute >= start or minute < end      # over midnight


class State:
    """What is happening right now. Each source is only asked when a rule needs it, once per look."""

    def __init__(self, window=("", False), minute=None):
        self.window, self.fullscreen = window
        self.minute = minute
        self._cache = {}

    def _once(self, name, fn):
        if name not in self._cache:
            self._cache[name] = fn()
        return self._cache[name]

    def mic_users(self):
        return self._once("mic", lambda: active_streams(_streams("source-outputs")))

    def players(self):
        return self._once("audio", lambda: active_streams(_streams("sink-inputs")))

    def mic_muted(self):
        return self._once("muted", lambda: "yes" in _run("pactl", "get-source-mute", "@DEFAULT_SOURCE@"))

    def camera(self):
        return self._once("camera", camera_used)

    def processes(self):
        return self._once("processes", process_names)

    def locked(self):
        return self._once("locked", screen_locked)

    def now(self):
        if self.minute is not None:
            return self.minute
        t = time.localtime()
        return t.tm_hour * 60 + t.tm_min


def happening(rule, state):
    event, value = rule.get("event"), str(rule.get("value", "")).strip().lower()
    if event == "window":
        return bool(value) and value in state.window.lower()
    if event == "fullscreen":
        return state.fullscreen and value in state.window.lower()
    if event == "mic_used":
        return any(value in n for n in state.mic_users())
    if event == "audio":
        return any(value in n for n in state.players())
    if event == "mic_muted":
        return state.mic_muted()
    if event == "camera":
        return state.camera()
    if event == "process":
        return bool(value) and any(value == n or value == n.rsplit(".", 1)[0] for n in state.processes())
    if event == "locked":
        return state.locked()
    if event == "time":
        span = time_range(value)
        return span is not None and in_time(span, state.now())
    return False


class Engine:
    def __init__(self):
        self.winner = None                  # key of the rule in effect
        self.base = None                    # layer before the first rule took over

    def reset(self):
        self.winner, self.base = None, None

    def decide(self, rules, state, active, enabled, default=0):
        """The layer to switch to now, or None. `active`: layer of the macropad, `enabled`: usable layers."""
        rule = next((r for r in rules if r.get("layer") in enabled and happening(r, state)), None)
        key = None if rule is None else (rule["event"], rule.get("value", ""), rule["layer"])
        if key == self.winner:
            return None                     # nothing new: leave the layer alone
        had = self.winner
        self.winner = key
        if rule is not None:
            if had is None:
                self.base = active
            target = rule["layer"]
        else:
            target = default or self.base
            self.base = None
        return target if target in enabled and target != active else None
