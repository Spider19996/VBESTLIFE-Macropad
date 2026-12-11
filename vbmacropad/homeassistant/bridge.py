"""Lasting MQTT connection for the Home Assistant service: the LEDs as lights, and the keys that are shown
in Home Assistant without being assigned to it (no Qt, no extra packages).

Lights: "all" (every key) and "key_1".."key_16" (a single key wins over "all"). Home Assistant can only set
colours; they lie over the normal lighting, are held in the macropad's RAM and expire on their own.
The lights are always "available" and Home Assistant sends its commands retained: the MQTT server keeps
the last one, so it also arrives if the PC was off. The state is saved on the PC too.
Keys: the custom firmware reports presses while this service asks for it (03 F7), whatever the key sends.
"""
import json, os, select, socket, ssl, struct, threading, time

from vbmacropad import core as c
from vbmacropad.homeassistant import claims, mqtt
from vbmacropad.log import log
from vbmacropad.storage.settings import load_settings
from vbmacropad.device import macropad as hw

KEEPALIVE = 60
LED_TTL, LED_RENEW = 8, 3.0                 # seconds
REPORT_TTL, REPORT_RENEW = 30, 10.0
RETRY = 10.0
SILENCE = KEEPALIVE * 1.5                   # nothing from the broker for this long (pings included): dead


def relevant(cfg):
    """The settings a connection depends on. The service itself also saves the settings file (what it has
    announced); that must not make it reconnect."""
    return [cfg.get(k) for k in ("enabled", "host", "port", "user", "password", "tls", "topic", "discovery",
                                 "prefix", "expose", "leds")]


def light_ids(cfg):
    mode = cfg.get("leds", "off")
    if mode == "off":
        return []
    return ["all"] + ([f"key_{n}" for n in range(1, c.N_LEDS + 1)] if mode == "each" else [])


def light_topic(cfg, ident, kind):
    return f"{cfg['topic'] or mqtt.NODE}/light/{ident}/{kind}"


def status_topic(cfg):
    return f"{cfg['topic'] or mqtt.NODE}/status"


def light_discovery_topic(cfg, ident):
    return f"{cfg['prefix'] or mqtt.DEFAULT_PREFIX}/light/{mqtt.NODE}/{ident}/config"


def light_discovery(cfg, ident):
    name = mqtt.T("Alle LEDs") if ident == "all" else mqtt.T("LED Taste {n}").format(n=ident[4:])
    data = {"name": name, "unique_id": f"{mqtt.NODE}_light_{ident}", "schema": "json",
            "command_topic": light_topic(cfg, ident, "set"), "state_topic": light_topic(cfg, ident, "state"),
            "retain": True, "brightness": True, "supported_color_modes": ["rgb"],
            "device": {"identifiers": [mqtt.NODE], "name": "Makropad", "manufacturer": "VBESTLIFE",
                       "model": "USB macropad"}}
    return light_discovery_topic(cfg, ident), json.dumps(data, ensure_ascii=False), True


def lights_file():
    return os.path.join(os.path.dirname(mqtt.CONFIG), "ha-lights.json")


class Lights:
    """What Home Assistant wants the LEDs to show."""

    def __init__(self):
        self.state = {}                     # id -> {"on", "brightness", "rgb"}

    def load(self):
        try:
            with open(lights_file(), encoding="utf-8") as f:
                saved = json.load(f)
            for ident, light in saved.items():
                self.command(ident, json.dumps(light))
        except (OSError, ValueError, AttributeError):
            pass

    def save(self):
        """In the format of Home Assistant's own commands, so that loading uses the same checks."""
        data = {ident: json.loads(self.as_json(ident)) for ident in self.state}
        try:
            with open(lights_file() + ".tmp", "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(lights_file() + ".tmp", lights_file())
        except OSError as e:
            log.warning("Home Assistant: Lichter nicht gespeichert: %s", e)

    def get(self, ident):
        return self.state.setdefault(ident, {"on": False, "brightness": 255, "rgb": (255, 255, 255)})

    def command(self, ident, payload):
        """A message from Home Assistant -> the new state as JSON, or None if it is not usable."""
        try:
            data = json.loads(payload)
            if not isinstance(data, dict) or not {"state", "brightness", "color"} & set(data):
                return None
            light = dict(self.get(ident))
            if "state" in data:
                light["on"] = str(data["state"]).upper() == "ON"
            if "brightness" in data:
                light["brightness"] = max(0, min(255, int(data["brightness"])))
            if "color" in data:
                light["rgb"] = tuple(max(0, min(255, int(data["color"][k]))) for k in ("r", "g", "b"))
        except (ValueError, TypeError, KeyError, AttributeError):
            return None
        self.state[ident] = light
        return self.as_json(ident)

    def as_json(self, ident):
        light = self.get(ident)
        return json.dumps({"state": "ON" if light["on"] else "OFF", "brightness": light["brightness"],
                           "color_mode": "rgb", "color": dict(zip("rgb", light["rgb"]))})

    def colors(self):
        """{key: (r, g, b)} that must be shown now."""
        out = {}
        for key in range(1, c.N_LEDS + 1):
            for ident in (f"key_{key}", "all"):
                light = self.state.get(ident)
                if light and light["on"]:
                    out[key] = tuple(v * light["brightness"] // 255 for v in light["rgb"])
                    break
        return out


def publish_frame(topic, payload, retain=False):
    """PUBLISH with QoS 0."""
    return mqtt.packet(0x30 | int(retain), mqtt._text(topic) + payload.encode())


def subscribe_frame(number, topic):
    return mqtt.packet(0x82, struct.pack(">H", number) + mqtt._text(topic) + b"\0")


def connect_frame(cfg, client_id):
    """CONNECT with a last will: the broker reports "offline" if this connection dies."""
    flags, payload = 0x02 | 0x04 | 0x20, mqtt._text(client_id) + mqtt._text(status_topic(cfg)) + mqtt._text("offline")
    if cfg["user"]:
        flags |= 0x80
        payload += mqtt._text(cfg["user"])
        if cfg["password"]:
            flags |= 0x40
            payload += mqtt._text(cfg["password"])
    return mqtt.packet(0x10, mqtt._text("MQTT") + bytes([4, flags]) + struct.pack(">H", KEEPALIVE) + payload)


def parse_publish(first, body):
    """(topic, payload) of a received PUBLISH."""
    length = struct.unpack_from(">H", body)[0]
    topic = body[2:2 + length].decode(errors="replace")
    start = 2 + length + (2 if first & 0x06 else 0)         # QoS > 0 carries a packet number
    return topic, body[start:].decode(errors="replace")


def read_frame(sock):
    """(first byte, body) of the next packet."""
    first = mqtt._exact(sock, 1)[0]
    length = shift = 0
    while True:
        byte = mqtt._exact(sock, 1)[0]
        length |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            break
        if shift > 21:
            raise mqtt.MqttError("bad length")
    if length > 65536:
        raise mqtt.MqttError("packet too large")
    return first, mqtt._exact(sock, length) if length else b""


class Bridge:
    def __init__(self, direct, open_device=None):
        """direct(name, pressed or None) handles a reported key; direct(None, None) only lets time pass."""
        self.direct = direct
        self.lights = Lights()
        self.lights.load()
        self.open_device = open_device or self._open_device
        self.pad = None
        self.shown = {}
        self.said = set()                   # keys last reported as coloured by Home Assistant
        self.renewed = self.asked = 0.0
        self.stop = threading.Event()

    # -- the macropad (configuration channel)
    @staticmethod
    def _open_device():
        dev = hw.find_device()
        if not dev:
            return None
        try:
            return hw.Macropad(dev["path"])
        except hw.DeviceError:
            return None

    def device(self):
        if self.pad is None:
            self.pad = self.open_device()
            self.shown, self.asked = {}, 0.0
        return self.pad

    def drop_device(self):
        if self.pad is not None:
            self.pad.close()
        self.pad = None

    def update_device(self, want_keys, now):
        """Renew the request for key reports and the LED colours."""
        pad = self.device()
        if pad is None:
            return
        try:
            if want_keys and now - self.asked >= REPORT_RENEW:
                pad.send([0xF7, 1, REPORT_TTL])
                self.asked = now
            colors = self.lights.colors()
            renew = now - self.renewed >= LED_RENEW
            if renew or set(colors) != self.said:
                claims.claim("ha", colors, LED_TTL)
                self.said = set(colors)
            theirs = claims.claimed("pc")           # the window shows these: neither colour nor clear them
            wanted = {k: v for k, v in colors.items() if k not in theirs}
            for key in [k for k in self.shown if k not in wanted and k not in theirs]:
                pad.live_clear(key)
            sleeps = "ha" in ((load_settings().get("live") or {}).get("standby_off") or [])
            for key, rgb in wanted.items():
                if renew or self.shown.get(key) != rgb:
                    pad.live_led(key, rgb, LED_TTL, sleeps)
            if renew:
                self.renewed = now
            self.shown = wanted
        except (hw.DeviceError, OSError):
            self.drop_device()

    def read_device(self):
        try:
            data = os.read(self.pad.fd, 128)
        except BlockingIOError:
            return
        except OSError:
            self.drop_device()
            return
        if len(data) >= 5 and data[0] == c.REPORT_ID and data[1] == 0xF7:
            key, pressed, layer = data[2], data[3], data[4]
            if (1 <= key <= c.N_KEYS or key == c.BUTTON_KEY) and 1 <= layer <= c.MAX_LAYERS:
                self.direct(mqtt.input_id(layer, key), bool(pressed))

    # -- the broker
    def connect(self, cfg):
        sock = socket.create_connection((cfg["host"], int(cfg["port"])), timeout=mqtt.TIMEOUT)
        if cfg["tls"]:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=cfg["host"])
        sock.sendall(connect_frame(cfg, f"{mqtt.NODE}-bridge-{os.getpid()}"))
        first, body = read_frame(sock)
        if first >> 4 != 2 or len(body) < 2 or body[1]:
            sock.close()
            raise mqtt.MqttError("connection refused")
        # lights that are no longer wanted disappear from Home Assistant
        wanted = {light_discovery_topic(cfg, i) for i in light_ids(cfg)} if cfg["discovery"] else set()
        for topic in cfg.get("lights_announced", []):
            if topic not in wanted:
                sock.sendall(publish_frame(topic, "", True))
                ident = topic.split("/")[-2]
                if ident not in light_ids(cfg):             # and forget the command the server keeps
                    sock.sendall(publish_frame(light_topic(cfg, ident, "set"), "", True))
        if cfg["discovery"]:
            for ident in light_ids(cfg):
                sock.sendall(publish_frame(*light_discovery(cfg, ident)))
        if sorted(wanted) != cfg.get("lights_announced", []):
            saved = mqtt.load_config()
            saved["lights_announced"] = sorted(wanted)
            mqtt.save_config(saved)
        sock.sendall(publish_frame(status_topic(cfg), "online", True))
        if light_ids(cfg):
            sock.sendall(subscribe_frame(1, light_topic(cfg, "+", "set")))
            for ident in light_ids(cfg):
                sock.sendall(publish_frame(light_topic(cfg, ident, "state"), self.lights.as_json(ident), True))
        return sock

    def message(self, cfg, sock, topic, payload):
        parts = topic.split("/")
        if len(parts) >= 3 and parts[-1] == "set" and parts[-3] == "light" and parts[-2] in light_ids(cfg):
            state = self.lights.command(parts[-2], payload)
            if state:
                self.lights.save()
                sock.sendall(publish_frame(light_topic(cfg, parts[-2], "state"), state, True))

    def changed(self, cfg):
        """True once the user saved other settings."""
        stamp = mqtt.load_config_stamp()
        if stamp == self.stamp:
            return False
        self.stamp = stamp
        return relevant(mqtt.load_config()) != relevant(cfg)

    def session(self, cfg, want_keys):
        """One connection, until it breaks or the settings change."""
        sock = self.connect(cfg)
        log.info("Home Assistant: dauerhaft verbunden (%d Lichter, Tasten direkt: %s)", len(light_ids(cfg)),
                 want_keys)
        pinged = heard = time.monotonic()
        try:
            while not self.stop.is_set() and not self.changed(cfg):
                now = time.monotonic()
                self.update_device(want_keys, now)
                self.direct(None, None)
                if now - pinged >= KEEPALIVE / 2:
                    sock.sendall(mqtt.packet(0xC0, b""))
                    pinged = now
                if now - heard > SILENCE:       # e.g. after standby: the connection only looks alive
                    raise mqtt.MqttError("no answer from the broker")
                fds = [sock] + ([self.pad.fd] if self.pad is not None else [])
                ready = select.select(fds, [], [], 0.05)[0]
                if self.pad is not None and self.pad.fd in ready:
                    self.read_device()
                if sock in ready or getattr(sock, "pending", lambda: 0)():
                    first, body = read_frame(sock)
                    heard = time.monotonic()
                    if first >> 4 == 3:
                        self.message(cfg, sock, *parse_publish(first, body))
        finally:
            try:
                sock.sendall(publish_frame(status_topic(cfg), "offline", True))
                sock.close()
            except OSError:
                pass

    def run(self):
        while not self.stop.is_set():
            self.stamp = mqtt.load_config_stamp()
            cfg = mqtt.load_config()
            want_keys = cfg.get("expose", "assigned") != "assigned"
            if not (cfg["enabled"] and cfg["host"] and (want_keys or light_ids(cfg)
                                                          or cfg.get("lights_announced"))):
                self.drop_device()
                self.stop.wait(RETRY)
                continue
            try:
                self.session(cfg, want_keys)
            except (OSError, ValueError, struct.error) as e:
                log.warning("Home Assistant: Verbindung verloren: %s", e)
                self.stop.wait(RETRY)
