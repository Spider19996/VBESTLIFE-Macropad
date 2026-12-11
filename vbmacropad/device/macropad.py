"""Finding and talking to the macropad."""
import glob, math, os, select, time

from vbmacropad.core.setup import DEVICE_SETTINGS, EFFECT_SETTINGS, Setup
from vbmacropad.i18n import T
from vbmacropad.log import log
from vbmacropad.core import config, extras
from vbmacropad.core.constants import CMD_EXTRA, POOL_SIZE, MAX_ENTRIES, CMD_SYSTEM, SYSTEM_FIELDS, SYSTEM_PROBE, IDLE_MARK, MAX_IDLE, SETTING_IDLE_SECONDS, ANIM_NUMBERS, BASE_LAYERS, BUTTON_KEY, CMD_LAYER, CMD_LIGHT_WRITE, CMD_LIVE, CMD_QUERY, CMD_READ, CMD_SETTING, COMMIT, CONFIG_DESC_START, FX_BASE, FX_FIELDS, LIGHT, LIGHT_MODES, LIGHT_NUMBERS, MAX_LAYERS, MIN_FIRMWARE, MSG_LEN, N_KEYS, N_LEDS, OFF_KEY, OFF_LAYER, REPORT_ID, SETTING_LAYER_RGB, USB_PID, USB_VID
from vbmacropad.core.keys import KEY_NAME, MEDIA_LABEL, display_key, key_label, key_short
from vbmacropad.core.actions import _signed
from vbmacropad.core.protocol import decode, decode_light, encode, encode_light, message, same_binding, send_order
from vbmacropad.core.config import set_layer_count


# ---------------------------------------------------------------- device discovery
SYSFS = os.environ.get("MACROPAD_SYSFS") or "/sys/class/hidraw"     # replaceable for tests

_selected = None                                                    # selected device (port id)

def _uevent(text):
    return dict(ln.split("=", 1) for ln in text.splitlines() if "=" in ln)

def find_devices():
    """All connected macropads: [{'path', 'phys', 'port', 'label', 'events'}].
    'path' is the configuration node, 'events' the hidraw node that sends the key presses."""
    nodes = {}
    for d in sorted(glob.glob(SYSFS + "/hidraw*")):
        try:
            with open(d + "/device/uevent") as f:
                uevent = f.read()
            with open(d + "/device/report_descriptor", "rb") as f:
                desc = f.read()
        except OSError:
            continue
        if f"0000{USB_VID:04X}:0000{USB_PID:04X}" not in uevent.upper():
            continue                                                # other devices are never touched
        ev = _uevent(uevent)
        base = ev.get("HID_PHYS", "").rsplit("/", 1)[0] or os.path.basename(d)
        entry = nodes.setdefault(base, {"phys": base, "port": base.rsplit("-", 1)[-1],
                                        "path": None, "events": None})
        if desc.startswith(CONFIG_DESC_START):
            entry["path"] = "/dev/" + os.path.basename(d)
        else:
            entry["events"] = "/dev/" + os.path.basename(d)
    out = []
    for e in nodes.values():
        if e["path"]:
            e["label"] = T("Makropad (USB {port})").format(port=e["port"])
            out.append(e)
    return out

def set_selected(phys):
    global _selected
    _selected = phys or None

def find_device():
    devs = find_devices()
    if _selected:
        return next((d for d in devs if d["phys"] == _selected), None)
    return devs[0] if devs else None

def free_ram(pages, probe_pages, heap_total):
    """Free bytes from the number of free memory pages. The page size (a power of two) follows from how many
    pages SYSTEM_PROBE bytes took. None if the numbers do not fit together."""
    taken = pages - probe_pages
    if probe_pages <= 0 or taken <= 0:
        return None
    size = 1 << max(round(math.log2(SYSTEM_PROBE / taken)), 0)
    return pages * size if 0 < pages * size <= heap_total else None


class DeviceError(Exception):
    pass

# ---------------------------------------------------------------- device access
class Macropad:
    """Open configuration channel of one macropad."""

    TIMEOUT = float(os.environ.get("MACROPAD_TIMEOUT", 1.0))      # seconds per answer
    COMMIT_WAIT = 0.2

    def __init__(self, path=None):
        if path is None:
            dev = find_device()
            if not dev:
                raise DeviceError(T("Kein Makropad gefunden (USB 514c:8850)."))
            path = dev["path"]
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError:
            raise DeviceError(T("Keine Berechtigung für {path}. Bitte ./install.sh ausführen und das "
                                "Makropad neu einstecken.").format(path=path)) from None
        except OSError as e:
            raise DeviceError(str(e)) from None
        self.layout = None
        self.firmware = None

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    # -- low level
    def _drain(self):
        """Throw away answers that are still waiting."""
        while select.select([self.fd], [], [], 0)[0]:
            try:
                os.read(self.fd, 128)
            except BlockingIOError:
                break

    def send(self, payload):
        msg = payload if len(payload) == MSG_LEN + 1 else message(payload)
        log.debug("-> %s", msg[:24].hex(" "))
        try:
            os.write(self.fd, msg)
        except OSError as e:
            raise DeviceError(T("Schreiben fehlgeschlagen: {err}").format(err=e)) from None

    def receive(self, expect=None, timeout=None):
        """One answer (65 bytes incl. report ID) to the command `expect`. Other answers are skipped:
        every program that has the device open sees all answers. Raises DeviceError on timeout."""
        end = time.monotonic() + (timeout or self.TIMEOUT)
        while True:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                raise DeviceError(T("Das Makropad antwortet nicht."))
            try:
                data = os.read(self.fd, 128)
            except BlockingIOError:
                continue
            if len(data) > 1 and data[0] == REPORT_ID and expect in (None, data[1]):
                log.debug("<- %s", data[:24].hex(" "))
                return data.ljust(MSG_LEN + 1, b"\0")

    # -- lighting (one mode and 16 colours per layer)
    def read_light(self, layer):
        """(mode, [16 x (r, g, b)]) of one layer (1..3)."""
        self.check_supported()
        self._drain()
        self.send([CMD_READ, LIGHT, layer - 1])
        return decode_light(self.receive(CMD_READ))

    def read_lights(self):
        return {layer: self.read_light(layer) for layer in config.LAYERS}

    def write_lights(self, lights, show=None):
        """lights: {layer: (mode, colors)}. Shown and stored right away; verified by reading back.
        The device displays whatever lighting message it received LAST, even if another layer is
        active (it is correct again after switching layers). `show` = layer to send last.
        No commit here: a commit after lighting messages keeps the device from showing them."""
        self.check_supported()
        lights = {layer: (mode, [tuple(x) for x in colors]) for layer, (mode, colors) in lights.items()}
        if show is not None and lights and show not in lights:
            lights[show] = self.read_light(show)                      # unchanged, only to display it
        for layer, (mode, colors) in send_order(lights, show):
            log.info("Schreibe Beleuchtung Ebene %d: Modus %d", layer, mode)
            self.send(encode_light(layer, mode, colors))
            time.sleep(0.002)
        time.sleep(self.COMMIT_WAIT)                    # give the device time to store it
        for layer, (mode, colors) in sorted(lights.items()):
            got = self.read_light(layer)
            if got != (mode, [tuple(x) for x in colors]):
                log.error("Prüfung Beleuchtung %d: geschrieben %s, gelesen %s", layer, (mode, colors), got)
                raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                                  .format(what=f"{T('Beleuchtung')}, {T('Ebene {n}').format(n=layer)}"))

    # -- commands
    def query(self):
        """Ask for layout and firmware. Returns ((keys, knobs), firmware version).
        Answer: 03 FB <keys> <knobs> <firmware>."""
        self._drain()
        self.send([CMD_QUERY, CMD_QUERY, CMD_QUERY])
        r = self.receive(CMD_QUERY)
        self.layout, self.firmware = (r[2], r[3]), r[4]
        log.info("Makropad %s: %d Tasten, %d Regler, Firmware %d", self.path, r[2], r[3], r[4])
        return self.layout, self.firmware

    def check_supported(self):
        if self.firmware is None:
            self.query()
        if self.firmware < MIN_FIRMWARE:
            raise DeviceError(T("Firmware {fw} wird nicht unterstützt (nur Firmware 10 und neuer).")
                              .format(fw=self.firmware))

    def layer_info(self, switch_to=None, mask=None):
        """(active layer, number of layers, mask of enabled layers; bit 0 = layer 1) - after switching to
        `switch_to` or enabling the layers in `mask`. Only firmware with this extension answers, else None."""
        if switch_to is not None and not 1 <= switch_to <= MAX_LAYERS:
            raise ValueError(switch_to)
        if mask is not None and not 1 <= mask < 1 << MAX_LAYERS:
            raise ValueError(mask)
        self._drain()
        self.send([CMD_LAYER, 0xFE, mask & 0xFF, mask >> 8] if mask is not None else [CMD_LAYER, switch_to or 0])
        try:
            r = self.receive(CMD_LAYER, timeout=0.3)
        except DeviceError:
            return None
        if not 1 <= r[2] <= MAX_LAYERS:
            return None
        count = r[3] if BASE_LAYERS <= r[3] <= MAX_LAYERS else BASE_LAYERS
        mask = r[4] | (r[6] << 8 if count > 8 else 0)       # the high byte from firmware v24 on
        return r[2], count, mask or (1 << count) - 1

    def setting(self, number, value=None):
        """A setting stored on the macropad (needs firmware support): read it, or store `value`.
        Returns the current value, or None if the firmware does not know it."""
        if value is not None and not 0 <= value <= 255:
            raise ValueError(value)
        self._drain()
        self.send([CMD_SETTING, 0, number] if value is None else [CMD_SETTING, 1, number, value])
        try:
            # storing can take a while: the firmware writes the flash (sometimes erasing a block) and reads it back
            r = self.receive(CMD_SETTING, timeout=0.6 if value is None else 3.0)
        except DeviceError:
            if value is None:
                return None
            time.sleep(0.2)                         # no answer in time: look what is stored now
            return self.setting(number)
        return r[3] if r[2] == number and r[4] else None

    def custom_version(self):
        """(build, release) the custom firmware reports about itself; None with the manufacturer's firmware.
        The build is an internal counter the program uses to know what the firmware can do; the release is
        the version shown to people (firmware 2 and newer, older builds report 0 = None)."""
        self._drain()
        self.send([CMD_LAYER, 0])
        try:
            r = self.receive(CMD_LAYER, timeout=0.3)
        except DeviceError:
            return None
        return (r[5], r[7] or None) if r[5] else None

    def build_number(self):
        """Internal build number of the custom firmware; None with the manufacturer's firmware."""
        version = self.custom_version()
        return version and version[0]

    def idle_time(self):
        """Seconds without input after which the LEDs go off (0 = never), or None without firmware support."""
        minutes, stored = self.setting(LIGHT_NUMBERS["idle"]), self.setting(SETTING_IDLE_SECONDS)
        if minutes is None or stored is None:
            return None
        return minutes * 60 + (stored - IDLE_MARK if IDLE_MARK <= stored < IDLE_MARK + 60 else 0)

    def set_idle_time(self, seconds):
        """Store the idle time; True if the macropad confirmed it."""
        if not 0 <= seconds <= MAX_IDLE:
            raise ValueError(seconds)
        minutes, rest = divmod(seconds, 60)
        wanted = [(LIGHT_NUMBERS["idle"], minutes), (SETTING_IDLE_SECONDS, IDLE_MARK + rest if rest else 0)]
        return all(self.setting(number, value) == value for number, value in wanted)

    def system_info(self):
        """{name: number} of SYSTEM_FIELDS (bytes, Hz, seconds) plus "ram_free" in bytes if it could be
        measured, or None if the firmware cannot tell."""
        self._drain()
        self.send([CMD_SYSTEM])
        try:
            r = self.receive(CMD_SYSTEM, timeout=0.4)
        except DeviceError:
            return None
        if r[2] != 2:
            return None
        found = {name: int.from_bytes(r[3 + 4 * i:7 + 4 * i], "little") for i, name in enumerate(SYSTEM_FIELDS)}
        free = free_ram(found["free_pages"], found["probe_pages"], found["heap_total"])
        if free is not None:
            found["ram_free"] = free
        return found

    def anim_settings(self):
        """All start animation settings as {name: value}, or None if the firmware does not have them."""
        out = {}
        for name, number in ANIM_NUMBERS.items():
            value = self.setting(number)
            if value is None:
                return None
            out[name] = value
        return out

    def store_anim_settings(self, changes):
        """Store {name: value}; True if the macropad confirmed every value as saved in its memory."""
        return all(self.setting(ANIM_NUMBERS[name], value) == value for name, value in changes.items())

    def play_animation(self):
        self._drain()
        self.send([CMD_SETTING, 2, 0])

    def light_settings(self):
        """{"bright", "flash", "speed", "idle", "indicator", "colors": [(r, g, b) per layer]} or None without firmware
        support. Firmware before v24 knows only 8 layer colours and no "indicator"."""
        out = {}
        for name, number in LIGHT_NUMBERS.items():
            value = self.setting(number)
            if value is None and name != "indicator":
                return None
            if value is not None:
                out[name] = value
        flat = [self.setting(SETTING_LAYER_RGB + i) for i in range(3 * MAX_LAYERS)]
        if None in flat[:24]:
            return None
        flat = flat[:24] if None in flat else flat
        out["colors"] = [tuple(flat[i:i + 3]) for i in range(0, len(flat), 3)]
        return out

    def fx_settings(self, mode):
        """Settings of one effect as {name: value} (0 = default), or None without firmware support."""
        out = {}
        for name, field_nr in FX_FIELDS.items():
            value = self.setting(FX_BASE + mode * 8 + field_nr)
            if value is None:
                return None
            out[name] = value
        return out

    def store_fx_settings(self, mode, changes):
        return all(self.setting(FX_BASE + mode * 8 + FX_FIELDS[name], value) == value
                   for name, value in changes.items())

    def preview_light(self, mode, colors, seconds=6):
        """Show a lighting effect on the macropad without storing it (custom firmware)."""
        if mode not in LIGHT_MODES or len(colors) != N_LEDS or not 0 <= seconds <= 255:
            raise ValueError(mode)
        self.send([CMD_LIGHT_WRITE, 0xB1, seconds, mode] + [v for rgb in colors for v in rgb])

    def live_led(self, key, rgb, seconds=0, sleeps=False):
        """Show a colour on one key (1..16) without storing it; it disappears after `seconds` (0 = stays).
        With `sleeps` it goes out while the LEDs are off (idle, screen locked; firmware build 36 and newer)."""
        if not 1 <= key <= N_LEDS or not 0 <= seconds <= 255:
            raise ValueError(key)
        self.send([CMD_LIVE, 1, key, rgb[0], rgb[1], rgb[2], seconds, int(sleeps)])

    def live_clear(self, key=None):
        self.send([CMD_LIVE, 0] if key is None else [CMD_LIVE, 2, key])

    def pc_active(self):
        """Tell the macropad that the PC is being used: the time until the LEDs go off starts again."""
        self.send([CMD_LIVE, 3])

    def leds_off(self, seconds):
        """Keep the key LEDs off for `seconds` (0 = on again), e.g. while the screen is locked."""
        if not 0 <= seconds <= 255:
            raise ValueError(seconds)
        self.send([CMD_LIVE, 4, 0, 0, 0, 0, seconds])

    def active_layer(self, switch_to=None):
        info = self.layer_info(switch_to)
        return info[0] if info else None

    def detect_layers(self):
        """Set LAYERS to what this macropad has."""
        info = self.layer_info()
        set_layer_count(info[1] if info else BASE_LAYERS)
        return info

    def read_layer_raw(self, layer):
        """Stored bind messages of all keys of one layer: list of N_KEYS answers."""
        self.check_supported()
        self._drain()
        self.send([CMD_READ, N_KEYS, 0, layer])
        out = []
        while len(out) < N_KEYS:                    # answer k belongs to key k of this layer
            r = self.receive(CMD_READ)
            if r[OFF_KEY] == len(out) + 1 and r[OFF_LAYER] == layer:
                out.append(r)
        return out

    def read_button(self, layer):
        """What the layer button does on this layer (extension)."""
        self.check_supported()
        self._drain()
        self.send([CMD_READ, BUTTON_KEY, 0, layer])
        while True:                                 # the records of all keys come first, the button last
            r = self.receive(CMD_READ)
            if r[OFF_KEY] == BUTTON_KEY and r[OFF_LAYER] == layer:
                return decode(r)

    # -- did the macropad really store it? Reading back only shows its RAM; the flash can be full.
    STORAGE_FULL = -251                         # VM_WRITE_OVERFLOW of the chip's settings flash
    LIGHT_SAVE_WAIT = 1.3                       # the firmware stores lighting 1 s after the last change

    def save_errors(self):
        """(failed flash writes since the start, last one as entry | code << 16), or None if the firmware cannot
        tell (manufacturer's firmware, custom firmware before v17 always reports 0)."""
        if getattr(self, "_no_save_errors", False):
            return None
        info = self.system_info()
        if info is None:
            self._no_save_errors = True         # no answer at all: do not wait for it again
            return None
        return info.get("save_errors", 0), info.get("save_error_id", 0)

    def check_stored(self, before, wait=0.5):
        """Raise DeviceError if the macropad failed to store something since `before` (from save_errors())."""
        if before is None:
            return
        time.sleep(wait)                        # the firmware stores in its 10 ms task, after the commit
        after = self.save_errors()
        if not after or after[0] <= before[0]:
            return
        entry, code = after[1] & 0xFFFF, after[1] >> 16
        code = code - 0x10000 if code >= 0x8000 else code
        log.error("Speichern im Makropad fehlgeschlagen: %d Fehler, zuletzt Eintrag %d, Code %d",
                  after[0] - before[0], entry, code)
        if code == self.STORAGE_FULL:
            raise DeviceError(T("Der Speicher des Makropads ist voll: die Änderungen gelten nur bis zum Ausstecken. "
                                "Lange Tastenfolgen oder Belegungen auf nicht genutzten Ebenen entfernen und "
                                "erneut anwenden."))
        raise DeviceError(T("Das Makropad konnte nicht alles dauerhaft speichern (Eintrag {entry}, Fehler {code}); "
                            "die Änderungen gelten nur bis zum Ausstecken.").format(entry=entry, code=code))

    def write_button(self, actions, check=True):
        """{layer: Action} for the layer button; written, saved and read back."""
        before = self.save_errors() if check else None
        for layer, action in sorted(actions.items()):
            log.info("Schreibe Ebenentaste, Ebene %d: %s", layer, action.to_text())
            self.send(encode(BUTTON_KEY, layer, action))
            time.sleep(0.01)
        self.commit()
        for layer, action in sorted(actions.items()):
            got = self.read_button(layer)
            if encode(BUTTON_KEY, layer, got) != encode(BUTTON_KEY, layer, action):
                raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                                  .format(what=T("Ebenentaste")))
        self.check_stored(before)

    def read_setup(self, names=None):
        """(Setup, raw key records): everything stored on the macropad. Call detect_layers() first."""
        raw = self.read_all_raw()
        found = Setup(keys={n: [decode(r) for r in answers] for n, answers in raw.items()},
                      lights=self.read_lights(), names=dict(names or {}))
        if self.build_number() is not None:                    # the rest needs the custom firmware
            found.button = {n: self.read_button(n) for n in raw}
            for number in DEVICE_SETTINGS + EFFECT_SETTINGS:
                value = self.setting(number)
                if value is not None:
                    found.settings[number] = value
            info = self.layer_info()
            found.mask = info[2] if info else 0
            blob = self.read_extra()
            if blob is not None:
                extras.unpack(blob, found, raw)
        return found, raw

    def write_setup(self, changes, show=None):
        """Write exactly the Changes (layer names are not stored on the macropad)."""
        long_keys = [a for a in changes.keys.values() if len(a.entries()) > MAX_ENTRIES]
        if long_keys and self.build_number() is None:
            raise DeviceError(T("Folgen mit mehr als {n} Einträgen kann die Hersteller-Firmware nicht.")
                              .format(n=MAX_ENTRIES))
        before = self.save_errors()
        if changes.settings:
            self.revert_settings()                  # a preview must not look like the stored value
        if changes.pool is not None:
            self.write_extra(changes.pool)
        self.write_changes(changes.keys, check=False)
        if changes.button:
            self.write_button(changes.button, check=False)
        if changes.lights:
            self.write_lights(changes.lights, show=show)
        for number, value in sorted(changes.settings.items()):
            if self.setting(number, value) != value:
                raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                                  .format(what=f"{T('Einstellung')} {number}"))
        if changes.mask:
            info = self.layer_info(mask=changes.mask)
            if not info or info[2] != changes.mask:
                raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                                  .format(what=T("Eingeschaltete Ebenen")))
        self.check_stored(before, self.LIGHT_SAVE_WAIT if changes.lights else 0.5)

    def _read_extra_part(self, offset):
        self._drain()
        self.send([CMD_EXTRA, 0, offset >> 8, offset & 0xFF])
        while True:
            r = self.receive(CMD_EXTRA, timeout=0.6)
            if r[2] == 0 and (r[3] << 8 | r[4]) == offset:
                return bytes(r[6:6 + r[5]])

    def read_extra(self):
        """The used part of the extra memory, or None if the firmware has none."""
        try:
            data = self._read_extra_part(0)
        except DeviceError:
            return None
        length = data[4] | data[5] << 8 if len(data) >= 8 else 0
        if not 8 <= length <= POOL_SIZE or data[0] != 0x4D:
            return None
        while len(data) < length:
            part = self._read_extra_part(len(data))
            if not part:
                raise DeviceError(T("Das Makropad antwortet nicht."))
            data += part
        return data[:length]

    def write_extra(self, blob):
        """Replace the extra memory as a whole. The macropad checks it and keeps the old one if it is bad."""
        if len(blob) > POOL_SIZE:
            raise DeviceError(T("Der Zusatzspeicher des Makropads ist voll."))
        log.info("Schreibe Zusatzspeicher: %d Bytes", len(blob))
        for offset in range(0, len(blob), 58):
            part = blob[offset:offset + 58]
            self.send([CMD_EXTRA, 1, offset >> 8, offset & 0xFF, len(part), *part])
            time.sleep(0.003)
        self._drain()
        self.send([CMD_EXTRA, 2])
        answer = self.receive(CMD_EXTRA, timeout=2.0)
        if answer[2] != 2 or not answer[3] or self.read_extra() != blob:
            raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben nicht.")
                              .format(what=T("Zusatzspeicher")))

    def preview_settings(self, values):
        """Try {number: value} without storing it, until revert_settings() or unplugging."""
        for number, value in values.items():
            self._drain()
            self.send([CMD_SETTING, 3, number, value])
            self.receive(CMD_SETTING, timeout=0.6)

    def revert_settings(self):
        self._drain()
        self.send([CMD_SETTING, 4, 0])
        try:
            self.receive(CMD_SETTING, timeout=0.6)
        except DeviceError:
            pass

    def read_layer(self, layer):
        return [decode(r) for r in self.read_layer_raw(layer)]

    def read_all_raw(self):
        return {layer: self.read_layer_raw(layer) for layer in config.LAYERS}

    def bind(self, key_id, layer, action):
        self.check_supported()
        self.send(encode(key_id, layer, action))

    def commit(self):
        self.send(COMMIT)
        time.sleep(self.COMMIT_WAIT)

    def write_changes(self, changes, verify=True, check=True):
        """changes: {(layer, key_id): Action}. Writes, commits and reads back the touched layers; with `check`
        also makes sure the macropad stored them in its flash (see check_stored)."""
        if not changes:
            return
        self.check_supported()
        before = self.save_errors() if check else None
        wanted = {}
        for (layer, key_id), action in sorted(changes.items()):
            msg = encode(key_id, layer, action)
            wanted[(layer, key_id)] = msg
            log.info("Schreibe Ebene %d %s: %s", layer, key_short(key_id), action.to_text())
            self.send(msg)
        self.commit()
        if verify:
            for layer in sorted({lay for lay, _ in wanted}):
                got = self.read_layer_raw(layer)
                for (lay, key_id), msg in wanted.items():
                    if lay == layer and not same_binding(got[key_id - 1], msg):
                        log.error("Prüfung %d/%d: erwartet %s, gelesen %s", layer, key_id,
                                  msg[:24].hex(" "), got[key_id - 1][:24].hex(" "))
                        raise DeviceError(T("Prüfung fehlgeschlagen: {what} stimmt nach dem Schreiben "
                                            "nicht.").format(what=f"{T('Ebene {n}').format(n=layer)}, "
                                                              f"{key_label(key_id)}"))
        self.check_stored(before)

# ---------------------------------------------------------------- key press listener (key test)
class EventListener:
    """Reads the normal HID reports of the macropad (keyboard / mouse / media) for the key test."""

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def read(self, timeout=0.5):
        if not select.select([self.fd], [], [], timeout)[0]:
            return None
        try:
            return os.read(self.fd, 64)
        except BlockingIOError:
            return None

    def close(self):
        os.close(self.fd)

def describe_event(report):
    """HID input report -> readable text, or None for 'all keys released'."""
    if not report:
        return None
    rid, data = report[0], report[1:]
    if rid in (1, 4) and len(data) >= 2:                              # keyboard
        mods = [n for i, n in enumerate(("ctrl", "shift", "alt", "gui", "rctrl", "rshift", "ralt", "rgui"))
                if data[0] & (1 << i)]
        keys = [KEY_NAME.get(u, f"usage{u}") for u in data[2:] if u]
        if not mods and not keys:
            return None
        return "+".join(display_key(n) for n in mods + keys)
    if rid == 5 and len(data) >= 2:                                   # consumer control
        u = data[0] | (data[1] << 8)
        if not u:
            return None
        lbl = MEDIA_LABEL.get(u)
        return T(lbl) if lbl else f"{T('Medien')} 0x{u:03X}"
    if rid == 2 and len(data) >= 4:                                   # mouse
        b, w = data[0], _signed(data[3])
        if not b and not w and not data[1] and not data[2]:
            return None
        return f"{T('Maus')} b={b} dx={_signed(data[1])} dy={_signed(data[2])} w={w}"
    return report.hex(" ")


def firmware_name(custom, maker_number):
    """Text for the firmware: `custom` as from Macropad.custom_version(), `maker_number` from query()."""
    if custom is None:
        return T("Hersteller-Firmware (Version {n})").format(n=maker_number)
    build, release = custom
    if release is None:                             # builds before firmware 2 know only the counter
        return T("Custom-Firmware (Build {build})").format(build=build)
    return T("Custom-Firmware {release} (Build {build})").format(release=release, build=build)
