"""Which LEDs the window and the Home Assistant service want right now (no Qt).

Both colour the keys from the PC. The window decides who wins: the service says which keys Home Assistant
colours ("ha"), the window says which keys it shows itself ("pc"), and the service leaves those alone.
Each list expires, so nothing stays reserved when a program ends.
"""
import json, os, time

from vbmacropad import log as macropad_log


def _file(who):
    folder = os.environ.get("XDG_RUNTIME_DIR") or macropad_log.STATE_DIR
    return os.path.join(folder, f"vbestlife-macropad-leds-{who}.json")


def claim(who, keys, seconds):
    path = _file(who)
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"keys": sorted(keys), "until": time.time() + seconds}, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass                                    # then both just write, as without this file


def claimed(who):
    try:
        with open(_file(who), encoding="utf-8") as f:
            data = json.load(f)
        return set(data["keys"]) if time.time() < data["until"] else set()
    except (OSError, ValueError, KeyError, TypeError):
        return set()
