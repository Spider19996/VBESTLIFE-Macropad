"""The black screen function, the parts without GTK and Qt: what a key stores and which screens are open.

Stored value of a key: "toggle[;monitor=NAME|all][;delay=SECONDS][;on=RRGGBB][;off=RRGGBB]".
Open screens: the black screen process holds an flock on one file per monitor while it runs and writes its
PID and the monitor's name into it. A lock that nobody holds means nothing is open there (also after a crash).
"""
import fcntl, glob, os, re, tempfile

from vbmacropad.i18n import T

TOGGLE = "toggle"                       # the value with everything at its default
ALL = "all"                             # monitor: every monitor ("" = the one with the mouse)
DELAY = (0.5, 30.0, 2.0)                # seconds until the mouse pointer hides: min, max, default


def _delay_error():
    return ValueError(T("Zeiger ausblenden: Sekunden zwischen {a} und {b}.").format(a=DELAY[0], b=DELAY[1]))


def _rgb(text):
    if not re.match(r"^[0-9a-fA-F]{6}$", text):
        raise ValueError(T("Bitte etwas eingeben."))
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def _hex(rgb):
    return "{:02x}{:02x}{:02x}".format(*rgb)


def parse(value):
    """(monitor, delay, colors) of a stored value. monitor: "" = with the mouse, ALL, or part of a monitor
    name. colors: (rgb while on, rgb while off) that the key shows, each None = its normal light; None if
    neither is set. Raises ValueError."""
    monitor, delay, on, off = "", DELAY[2], None, None
    for part in value.split(";")[1:]:
        key, _, text = part.partition("=")
        if key == "on":
            on = _rgb(text)
        elif key == "off":
            off = _rgb(text)
        elif key == "monitor":
            monitor = text.strip()
        elif key == "delay":
            try:
                delay = float(text.replace(",", "."))
            except ValueError:
                raise _delay_error() from None
        else:
            raise ValueError(T("Bitte etwas eingeben."))
    if not DELAY[0] <= delay <= DELAY[1]:
        raise _delay_error()
    if len(monitor) > 60 or not monitor.isprintable() or any(ch in monitor for ch in ";="):
        raise ValueError(T("Bitte etwas eingeben."))
    return monitor, delay, (on, off) if on or off else None


def value(monitor="", delay=DELAY[2], colors=None):
    """The value that is stored; defaults are left out."""
    out = TOGGLE
    if monitor:
        out += f";monitor={monitor}"
    if abs(delay - DELAY[2]) > 1e-9:
        out += f";delay={delay:g}"
    for name, rgb in zip(("on", "off"), colors or ()):
        if rgb:
            out += f";{name}={_hex(rgb)}"
    return out


def monitor_text(monitor):
    return T("alle Monitore") if monitor == ALL else monitor or T("Monitor mit der Maus")


def details(stored):
    """What a key does, line by line."""
    monitor, delay, colors = parse(stored)
    lines = [T("Schwarzer Bildschirm an/aus"), f"{T('Monitor')}: {monitor_text(monitor)}",
             T("Zeiger ausblenden nach {s} s").format(s=f"{delay:g}")]
    for text, rgb in zip((T("Leuchtfarbe, wenn an: {c}"), T("Leuchtfarbe, wenn aus: {c}")), colors or ()):
        if rgb:
            lines.append(text.format(c="#" + _hex(rgb)))
    return lines


def label(stored):
    monitor = parse(stored)[0]
    return T("Schwarzer Bildschirm") + (f": {monitor_text(monitor)}" if monitor else "")


def arguments(stored):
    """Command line options of bin/macropad_blackscreen.py for this value."""
    monitor, delay, _colors = parse(stored)
    return ["-d", f"{delay:g}"] + (["-a"] if monitor == ALL else ["-m", monitor] if monitor else [])


# ---------------------------------------------------------------- which screens are open

PREFIX = "vbestlife-blackscreen-"


def folder():
    return os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()


def lock_path(key):
    """Lock file of one monitor; `key` names it (model and position)."""
    return os.path.join(folder(), PREFIX + "".join(ch if ch.isalnum() else "_" for ch in key) + ".lock")


def _read(f):
    f.seek(0)
    pid, _, label = f.read().partition("\n")
    try:
        return int(pid), label.strip()
    except ValueError:
        return -1, label.strip()


def holder(path):
    """(pid, monitor name) of the black screen that holds this file, or None."""
    try:
        with open(path, "a+") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return _read(f)
    except OSError:
        pass
    return None


def take(path, label):
    """Lock the file for this process. Returns the open file (keep it!) or the (pid, name) of the holder."""
    f = open(path, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        found = _read(f)
        f.close()
        return found
    f.seek(0)
    f.truncate()
    f.write(f"{os.getpid()}\n{label}")
    f.flush()
    return f


def open_monitors():
    """Names of the monitors that show a black screen right now."""
    names = []
    for path in sorted(glob.glob(os.path.join(folder(), PREFIX + "*.lock"))):
        if not path.endswith("start.lock"):
            found = holder(path)
            if found:
                names.append(found[1])
    return names


def active(monitor):
    """Is the black screen of a key on? monitor: "" (with the mouse) and "all" = on any monitor,
    else part of a monitor name."""
    names = open_monitors()
    if monitor in ("", ALL):
        return bool(names)
    return any(monitor.lower() in name.lower() for name in names)
