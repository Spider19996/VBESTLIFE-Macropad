"""Keep what is stored on the macropad (keys, lighting, layers, settings) over a firmware update.

A new image can move the area in which the custom firmware keeps its settings; flash.sh then resets them. So
everything is read before flashing and written back afterwards, with the same functions the program uses for
reading and "Apply".
"""
import time

from vbmacropad.core.setup import changes_between
from vbmacropad.device import macropad as hw
from vbmacropad.services import backups
from vbmacropad.storage import layer_names

ATTEMPTS = 3                                 # reading back can show a value that was stored with a delay


def take():
    """(Setup, path of the backup file) of the connected macropad, or None if there is none or it runs the
    manufacturer's firmware (nothing of ours to keep). A backup is filed as well, like before every write."""
    device = hw.find_device()
    if not device:
        return None
    with hw.Macropad(device["path"]) as pad:
        pad.query()
        if pad.custom_version() is None:
            return None
        pad.check_supported()
        pad.detect_layers()
        setup, raw = pad.read_setup(layer_names.load())
        return setup, backups.auto_backup(raw, pad.firmware, pad.layout, setup=setup)


def write_difference(pad, saved, sleep=time.sleep):
    """Write what differs between the macropad and `saved`; returns how many items were written. Raises
    DeviceError if something still differs after several attempts."""
    written = 0
    for _attempt in range(ATTEMPTS):
        current, _raw = pad.read_setup(saved.names)
        changes = changes_between(current, saved)
        missing = {number: value for number, value in saved.settings.items() if number not in current.settings}
        if not changes and not missing:
            return written
        if changes.for_device():
            pad.write_setup(changes)
        for number, value in sorted(missing.items()):          # a reset area does not hold these at all
            if pad.setting(number, value) != value:
                raise hw.DeviceError(f"Setting {number} was not stored.")
        written += changes.count() + len(missing)
        sleep(1)
    raise hw.DeviceError("After writing back, the macropad still differs from the saved state.")


def restore(saved, seconds=60, sleep=time.sleep, clock=time.monotonic):
    """Wait for the macropad to come back, then write `saved` back. Returns the number of items written."""
    end, last = clock() + seconds, None
    while clock() < end:
        try:
            device = hw.find_device()
            if device:
                with hw.Macropad(device["path"]) as pad:
                    pad.query()
                    if pad.custom_version() is not None:
                        pad.detect_layers()
                        return write_difference(pad, saved, sleep)
        except (hw.DeviceError, OSError) as error:               # it is still starting
            last = error
        sleep(1)
    raise hw.DeviceError(f"The macropad did not come back{': ' + str(last) if last else ''}.")
