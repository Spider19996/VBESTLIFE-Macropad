"""Home Assistant through MQTT (no Qt, no extra packages).

A macropad key assigned to Home Assistant is started by KDE like any other launch function. It
connects to the MQTT broker, sends one message and disconnects, so no service has to run in
the background. Home Assistant learns the keys through MQTT discovery: the macropad appears as a
device with one event entity per key, which can start automations.

Only the small part of MQTT 3.1.1 that is needed for publishing is implemented here.

The broker settings, including the password, are in ~/.config/vbestlife-macropad/mqtt.json, readable
for the user only. They are never part of backups, profiles, the KDE entry or the log.
"""
import hashlib, json, os, re, socket, ssl, struct

from vbmacropad import i18n
from vbmacropad.i18n import T
from vbmacropad.log import log

CONFIG = os.path.join(i18n.CONF_DIR, "mqtt.json")
NODE = "vbestlife_macropad"
DEFAULT_PREFIX = "homeassistant"
CLICK = "click"                     # the event type Home Assistant gets for a single short press
KEY_EVENTS = [CLICK, "double_click", "hold", "release"]       # told apart by macropad_listen
FORMAT = 3                          # raise when the discovery messages change: they are sent again
DEFAULTS = {"enabled": True, "host": "", "port": 1883, "user": "", "password": "", "tls": False,
            "topic": "", "discovery": True, "prefix": "", "long_ms": 600, "double_ms": 350,
            "press_keys": [], "muted_events": {}, "announced": [], "format": 0,
            # keys shown in Home Assistant: "assigned" (only those with the Home Assistant function), "all" (of
            # the layers in expose_layers) or "selected" (the names in exposed); leds: "off", "all", "each"
            "expose": "assigned", "expose_layers": [1], "exposed": [], "leds": "off", "lights_announced": []}
TIMEOUT = 5


class MqttError(OSError):
    """Could not deliver to the broker; the text is meant for the user."""


# ---------------------------------------------------------------- settings
def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f:
            data = json.load(f)
        cfg.update({k: v for k, v in data.items() if k in cfg and type(v) is type(cfg[k])})
    except (OSError, ValueError, AttributeError):
        pass
    return cfg


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    tmp = CONFIG + ".tmp"
    try:
        os.remove(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)     # private from the first byte on
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({k: cfg.get(k, v) for k, v in DEFAULTS.items()}, f, indent=1)
    os.replace(tmp, CONFIG)


def configured():
    cfg = load_config()
    return cfg["enabled"] and bool(cfg["host"])


# ---------------------------------------------------------------- the protocol
def _text(value):
    data = value.encode()
    return struct.pack(">H", len(data)) + data


def packet(header, body):
    length, n = bytearray(), len(body)
    while True:
        n, digit = n // 128, n % 128
        length.append(digit | (0x80 if n else 0))
        if not n:
            return bytes([header]) + bytes(length) + body


def connect_packet(cfg, client_id):
    flags, payload = 0x02, _text(client_id)                     # clean session
    if cfg["user"]:
        flags |= 0x80
        payload += _text(cfg["user"])
        if cfg["password"]:
            flags |= 0x40
            payload += _text(cfg["password"])
    return packet(0x10, _text("MQTT") + bytes([4, flags]) + struct.pack(">H", 30) + payload)


def publish_packet(number, topic, payload, retain):
    """PUBLISH with QoS 1: the broker confirms that it got the message."""
    return packet(0x32 | int(retain), _text(topic) + struct.pack(">H", number) + payload.encode())


def _exact(sock, n):
    data = b""
    while len(data) < n:
        part = sock.recv(n - len(data))
        if not part:
            raise MqttError(T("Der MQTT-Server hat die Verbindung getrennt."))
        data += part
    return data


def _receive(sock):
    header = _exact(sock, 1)[0]
    length = shift = 0
    while True:
        byte = _exact(sock, 1)[0]
        length |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            break
        if shift > 21:
            raise MqttError(T("Unerwartete Antwort. Ist das wirklich ein MQTT-Server?"))
    if length > 65536:
        raise MqttError(T("Unerwartete Antwort. Ist das wirklich ein MQTT-Server?"))
    return header >> 4, _exact(sock, length)


def publish(messages, cfg=None):
    """Send [(topic, payload, retain)] to the broker. Raises MqttError."""
    cfg = cfg or load_config()
    if not cfg["host"]:
        raise MqttError(T("MQTT ist noch nicht eingerichtet (Einstellungen → Home Assistant)."))
    try:
        sock = socket.create_connection((cfg["host"], int(cfg["port"])), timeout=TIMEOUT)
        try:
            if cfg["tls"]:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=cfg["host"])
            sock.sendall(connect_packet(cfg, f"{NODE}-{os.getpid()}"))
            kind, body = _receive(sock)
            if kind != 2 or len(body) < 2:
                raise MqttError(T("Unerwartete Antwort. Ist das wirklich ein MQTT-Server?"))
            if body[1] in (4, 5):
                raise MqttError(T("Anmeldung abgelehnt: Benutzer oder Passwort stimmt nicht."))
            if body[1]:
                raise MqttError(T("Der MQTT-Server lehnt die Verbindung ab (Code {n}).").format(n=body[1]))
            for number, (topic, payload, retain) in enumerate(messages, 1):
                sock.sendall(publish_packet(number, topic, payload, retain))
                kind, body = _receive(sock)
                if kind != 4 or body[:2] != struct.pack(">H", number):
                    raise MqttError(T("Der MQTT-Server hat die Nachricht nicht bestätigt."))
            sock.sendall(packet(0xE0, b""))                     # DISCONNECT
        finally:
            sock.close()
    except MqttError:
        raise
    except (OSError, ValueError, OverflowError) as e:
        raise MqttError(T("MQTT-Server nicht erreichbar: {err}").format(err=e)) from None


# ---------------------------------------------------------------- Home Assistant
def slug(name):
    """Stable id of a trigger name, usable in topics."""
    plain = name.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        plain = plain.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", plain).strip("_") or "t" + hashlib.sha1(name.encode()).hexdigest()[:8]


# Every physical input has a fixed trigger: "button_5", "knob_2_left", on other layers "layer2_button_5".
PARTS = {"left": "Regler {n} links", "press": "Regler {n} drücken", "right": "Regler {n} rechts"}
INPUT = re.compile(r"^(?:layer([2-8])_)?(?:button_([1-9]|1[0-6])|knob_([1-3])_(left|press|right))$")


def input_id(layer, key):
    """Trigger id of a key: key 1..16 are the buttons, then left, press, right for each knob."""
    if key == 26:                                  # the layer button (firmware extension)
        ident = "layer_button"
    elif key <= 16:
        ident = f"button_{key}"
    else:
        knob, part = divmod(key - 17, 3)
        ident = f"knob_{knob + 1}_{list(PARTS)[part]}"
    return ident if layer == 1 else f"layer{layer}_{ident}"


def is_turn(name):
    """Turning a knob: every notch is a single short pulse."""
    m = INPUT.match(name)
    return bool(m) and m.group(4) in ("left", "right")


def can_press(name):
    """Keys that report going down: everything that can be held."""
    return (bool(INPUT.match(name)) or name.endswith("layer_button")) and not is_turn(name)


def set_press(name, on):
    """Switch the extra "press" event (sent the moment a key goes down) for one key."""
    cfg = load_config()
    keys = set(cfg["press_keys"]) - {name}
    cfg["press_keys"] = sorted(keys | {name} if on else keys)
    cfg["format"] = 0                       # the event types changed: announce again
    save_config(cfg)


def set_event(name, event, on):
    """Switch one event of one key on or off. The last one stays: a key without any event is no trigger."""
    if event == "press":
        set_press(name, on)
        return
    cfg = load_config()
    muted = set(cfg["muted_events"].get(name, [])) - {event}
    if not on:
        muted.add(event)
    others = {k: v for k, v in cfg["muted_events"].items() if k != name}
    cfg["muted_events"] = {**others, name: sorted(muted)} if muted else others
    cfg["format"] = 0
    save_config(cfg)


def event_types(name, cfg=None):
    """Keys can be pressed in several ways; knob turns and freely named triggers only send "click"."""
    if not can_press(name):
        return [CLICK]
    cfg = cfg or DEFAULTS
    muted = cfg["muted_events"].get(name, [])
    wanted = (["press"] if name in cfg["press_keys"] else []) + [e for e in KEY_EVENTS if e not in muted]
    return wanted or [CLICK]


def all_inputs(layer):
    """The names of every key, knob direction and the layer button on one layer."""
    return [input_id(layer, key) for key in list(range(1, 26)) + [26]]


def exposed_names(cfg):
    """Names that Home Assistant shows even without a key being assigned to it."""
    if cfg["expose"] == "all":
        return [n for layer in cfg["expose_layers"] if 1 <= layer <= 8 for n in all_inputs(layer)]
    if cfg["expose"] == "selected":
        return list(cfg["exposed"])
    return []


def load_config_stamp():
    """Changes whenever the settings are saved."""
    try:
        return os.stat(CONFIG).st_mtime_ns
    except OSError:
        return 0


def display_name(name):
    """What Home Assistant shows: "Taste 5" for "button_5"; other names stay as they are."""
    layer_button = re.fullmatch(r"(?:layer([2-8])_)?layer_button", name)
    if layer_button:
        text = T("Ebenentaste")
        return T("Ebene {n}").format(n=layer_button[1]) + " " + text if layer_button[1] else text
    m = INPUT.match(name)
    if not m:
        return name
    layer, button, knob, part = m.groups()
    text = T("Taste {n}").format(n=button) if button else T(PARTS[part]).format(n=knob)
    return T("Ebene {n}").format(n=layer) + " " + text if layer else text


def clean_prefix(value):
    """A topic prefix as typed by the user; empty means "use the default". Raises ValueError."""
    value = value.strip().strip("/")
    if any(ch in value for ch in "+#") or any(ch.isspace() or not ch.isprintable() for ch in value):
        raise ValueError(T("Ein Präfix darf keine Leerzeichen, + oder # enthalten."))
    return value


def event_topic(cfg, name):
    return f"{cfg['topic'] or NODE}/{slug(name)}"


def event_message(cfg, name, event=CLICK):
    return event_topic(cfg, name), json.dumps({"event_type": event}), False      # never retain an event


def discovery_topic(cfg, name):
    return f"{cfg['prefix'] or DEFAULT_PREFIX}/event/{NODE}/{slug(name)}/config"


def discovery(cfg, name):
    """The retained message that creates the event entity of a key in Home Assistant."""
    data = {"name": display_name(name), "unique_id": f"{NODE}_{slug(name)}",
            "state_topic": event_topic(cfg, name), "event_types": event_types(name, cfg), "device_class": "button",
            "device": {"identifiers": [NODE], "name": "Makropad", "manufacturer": "VBESTLIFE",
                       "model": "USB macropad"}}
    return discovery_topic(cfg, name), json.dumps(data, ensure_ascii=False), True


def wanted_topics(cfg, names):
    return sorted({discovery_topic(cfg, n) for n in names}) if cfg["discovery"] else []


def _enabled(cfg):
    if not cfg["enabled"]:
        raise MqttError(T("MQTT ist ausgeschaltet."))


def check(cfg=None):
    """Only connect and log in. Raises MqttError."""
    cfg = cfg or load_config()
    _enabled(cfg)
    publish([], cfg)


def announce(names, cfg=None):
    """Make exactly these triggers known; ones that are no longer used are removed. Returns their number."""
    cfg = cfg or load_config()
    _enabled(cfg)
    wanted = wanted_topics(cfg, names)
    gone = [t for t in cfg["announced"] if t not in wanted]
    messages = [(t, "", True) for t in gone]                # an empty retained message deletes
    if cfg["discovery"]:
        messages += [discovery(cfg, n) for n in {slug(n): n for n in names}.values()]
    publish(messages, cfg)
    cfg["announced"], cfg["format"] = wanted, FORMAT
    save_config(cfg)
    log.info("MQTT: %d Auslöser angemeldet, %d entfernt", len(wanted), len(gone))
    return len(wanted)


def up_to_date(cfg, names):
    return cfg["announced"] == wanted_topics(cfg, names) and (not cfg["announced"] or cfg["format"] == FORMAT)


def fire(name, event=CLICK):
    """Something was done with a key."""
    cfg = load_config()
    _enabled(cfg)
    messages = [event_message(cfg, name, event)]
    new = cfg["discovery"] and discovery_topic(cfg, name) not in cfg["announced"]
    if new:                                         # first use: Home Assistant has to learn it first
        messages.insert(0, discovery(cfg, name))
    publish(messages, cfg)
    if new:
        cfg["announced"] = sorted(cfg["announced"] + [discovery_topic(cfg, name)])
        save_config(cfg)
    log.info("MQTT gesendet: %s %s", slug(name), event)
