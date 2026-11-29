"""Only one listener at a time: the background service holds a lock while it runs."""
import fcntl
import os

from vbmacropad import log as macropad_log


def lock_file():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or macropad_log.STATE_DIR, "vbestlife-macropad-ha.lock")


def take_lock():
    """File descriptor of the lock, or None if a listener already holds it."""
    fd = os.open(lock_file(), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def listening():
    """True while the service holds the lock *and* has the macropad open."""
    fd = take_lock()
    if fd is not None:
        os.close(fd)
        return False
    try:
        with open(lock_file()) as f:
            return f.read().strip() == "open"
    except OSError:
        return False
