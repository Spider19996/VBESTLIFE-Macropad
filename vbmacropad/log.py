"""Logging and crash detection for the macropad tool (no Qt dependency).

- Log file:      ~/.local/state/vbestlife-macropad/macropad.log (rotating, 3 x 512 KB)
- Crash report:  ~/.local/state/vbestlife-macropad/crash.log (Python traceback on SIGSEGV/SIGABRT)
- Crash check:   setup(track_run=True) creates a marker file that a clean exit deletes. If the next
                 start still finds it (and that process is gone), the previous run ended uncleanly.
                 Logging out or shutting down also leaves the marker behind (Qt exits hard when the
                 display server goes away), so after a new session or boot only a crash report counts.
Usage: `from macropad_log import log` and log.info("..."). Only the programs call setup().
"""
import atexit, faulthandler, logging, logging.handlers, os, sys

STATE_DIR = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"),
                         "vbestlife-macropad")
LOG_FILE = os.path.join(STATE_DIR, "macropad.log")
CRASH_FILE = os.path.join(STATE_DIR, "crash.log")
RUN_FLAG = os.path.join(STATE_DIR, "running")

log = logging.getLogger("macropad")
log.addHandler(logging.NullHandler())          # without setup() (e.g. in tests) nothing is written
_handler = None
_crash_fh = None
previous_crash = False                         # did the previous GUI run end uncleanly?


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _session_id():
    """Changes with every boot and every new Wayland session."""
    parts = []
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            parts.append(f.read().strip())
    except OSError:
        pass
    try:                                        # the compositor creates a new socket at every login
        st = os.stat(os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""),
                                  os.environ.get("WAYLAND_DISPLAY") or "wayland-0"))
        parts.append(f"{st.st_ino}.{st.st_ctime_ns}")
    except OSError:
        pass
    return "/".join(parts)


def _crash_size():
    try:
        return os.path.getsize(CRASH_FILE)
    except OSError:
        return 0


def _ended_uncleanly(marker):
    """marker = content of the flag file: PID, session, size of the crash report at that start."""
    pid, *rest = marker.split()
    if int(pid) == os.getpid():
        return False
    if len(rest) == 2 and rest[0] != _session_id():     # that session is over: the PID means nothing now
        return _crash_size() > int(rest[1])
    return not _pid_alive(int(pid))


def setup(debug=False, track_run=False):
    """Create the log file handler; with track_run also crash detection. Calling it twice is harmless."""
    global _handler, _crash_fh, previous_crash
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
    except OSError:
        return
    if _handler is None:
        try:
            _handler = logging.handlers.RotatingFileHandler(LOG_FILE, maxBytes=512 * 1024,
                                                            backupCount=2, encoding="utf-8")
        except OSError:
            return
        _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-8s %(message)s",
                                                "%Y-%m-%d %H:%M:%S"))
        log.addHandler(_handler)
        log.propagate = False
    log.setLevel(logging.DEBUG if debug else logging.INFO)
    if not track_run or _crash_fh is not None:
        return

    try:                                        # marker of the previous run
        with open(RUN_FLAG) as f:
            previous_crash = _ended_uncleanly(f.read())
    except (OSError, ValueError):
        previous_crash = False
    if previous_crash:
        log.warning("Der letzte Programmlauf wurde nicht sauber beendet.")
    try:
        with open(RUN_FLAG, "w") as f:
            f.write(f"{os.getpid()}\n{_session_id() or '-'}\n{_crash_size()}\n")
        atexit.register(_clean_exit)
        _crash_fh = open(CRASH_FILE, "a", encoding="utf-8")
        faulthandler.enable(_crash_fh)
    except OSError:
        pass

    def hook(kind, value, tb):                  # unhandled Python exceptions also go to the log
        log.critical("Unbehandelter Fehler", exc_info=(kind, value, tb))
        sys.__excepthook__(kind, value, tb)
    sys.excepthook = hook


def _clean_exit():
    try:
        os.remove(RUN_FLAG)
    except OSError:
        pass


def clear():
    """Empty the log file (the older rotated files are removed too)."""
    if _handler is not None:
        _handler.acquire()
        try:
            if _handler.stream:
                _handler.stream.seek(0)
                _handler.stream.truncate()
        finally:
            _handler.release()
    else:
        try:
            open(LOG_FILE, "w").close()
        except OSError:
            pass
    for n in (1, 2):
        try:
            os.remove(f"{LOG_FILE}.{n}")
        except OSError:
            pass


def only_problems(text):
    """Only warnings and errors, including the traceback lines that belong to them."""
    out, keep = [], False
    for line in text.splitlines():
        if line[:4].isdigit():                              # a new entry starts with the date
            keep = any(f" {level} " in line for level in ("WARNING", "ERROR", "CRITICAL"))
        if keep:
            out.append(line)
    return "\n".join(out)


def tail(lines=300, file=LOG_FILE):
    """Last lines of the log file (for the log window)."""
    try:
        with open(file, encoding="utf-8", errors="replace") as f:
            return "".join(f.readlines()[-lines:])
    except OSError:
        return ""
