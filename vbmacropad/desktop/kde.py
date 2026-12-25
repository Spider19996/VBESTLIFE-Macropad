"""Audio functions as KDE shortcuts, all collected in one entry "Makropad Audio" (no Qt).

The macropad sends Meta+Ctrl+Alt+<letter>. This module writes ONE .desktop file with one desktop
action per audio function and registers the shortcuts with KDE's global shortcut service. KDE runs
the commands itself, so this program does not have to be running.

    python3 macropad_kde.py remove             remove everything from KDE again (used by install.sh)
    python3 macropad_kde.py other OP A B       run by KDE: apply OP (up/down/mute) to whichever of the
                                               outputs A and B is NOT the active (default) one
    python3 macropad_kde.py run OP TARGET      run by KDE: apply OP to the output TARGET or "mic"
    python3 macropad_kde.py start KIND VALUE   run by KDE: start a program, web page, folder or command
                                               (VALUE is base64 encoded)
Both show the volume overlay of Plasma afterwards.

A function can snap: louder/quieter go to the next multiple of the step (43 % -> 45 % or 40 %).
"""
import base64, json, os, re, shutil, subprocess, sys, time

from vbmacropad import paths
from vbmacropad import core as c
from vbmacropad import i18n
from vbmacropad.homeassistant import mqtt
from vbmacropad.desktop import blackscreen_common as blackscreen
from vbmacropad.core import actions as core_actions
from vbmacropad.i18n import T
from vbmacropad import log as macropad_log
from vbmacropad.log import log
from vbmacropad.storage import settings as stored_settings

TABLE = os.path.join(i18n.CONF_DIR, "kde-audio.json")
LOCKS = os.path.join(i18n.CONF_DIR, "kde-locked.json")    # letters the user has locked
APPS = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "applications")
COMPONENT = "vbestlife-macropad-audio.desktop"
TITLE = "Makropad"
STEP = 5                        # default volume step in percent; set by the user: volume_step()
STEP_RANGE = (1, 20)
RELOAD_WAIT = 3.0               # seconds KDE needs to read a changed .desktop file before we register
MAX_VOLUME = 100                                        # "louder" never goes above this (percent)
MIC = "mic"
DEFAULT_SINK = "@DEFAULT_SINK@"                        # whichever output is active
LAUNCH = "launch"                                      # start something instead of changing the audio
LAUNCH_KINDS = [("program", "Programm"), ("url", "Webseite"), ("folder", "Ordner"), ("command", "Befehl"),
                ("mqtt", "Home Assistant"), ("blackscreen", "Schwarzer Bildschirm"),
                ("multi", "Mehrere Aktionen")]
NO_INPUT_KINDS = ("mqtt", "blackscreen")               # these need nothing typed in
STEP_KINDS = [k for k in LAUNCH_KINDS if k[0] not in ("multi", "blackscreen")] + [("wait", "Warten")]
MAX_STEPS, MAX_WAIT, STEP_GAP = 10, 30, 0.3             # actions per key, seconds
OTHER = "other"                                         # whichever of two outputs is not the active one
SCRIPT = paths.KDE_SCRIPT
GUI = paths.GUI_SCRIPT
OPS = [("up", "lauter"), ("down", "leiser"), ("mute", "stumm an/aus"), ("default", "als Standard wählen")]
LETTERS = "abcdefghijklmnopqrstuvwx"                    # y and z are swapped between layouts: left out
MODS = ["ctrl", "alt", "gui"]
QT_MODS = 0x04000000 | 0x08000000 | 0x10000000          # Ctrl, Alt, Meta
FLAGS_PRESENT_NO_AUTOLOAD = 2 | 4                       # without "present" the key is not grabbed
SAFE_NAME = re.compile(r"^[\w.:@+\-]+$")


def available():
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    return "KDE" in desktop and all(shutil.which(t) for t in ("busctl", "kbuildsycoca6", "pactl"))


def _run(*args):
    return subprocess.run(list(args), capture_output=True, text=True, timeout=15, check=True,
                          env={**os.environ, "LC_ALL": "C.UTF-8"}).stdout


def _accel(method, signature, *values):
    return _run("busctl", "--user", "call", "org.kde.kglobalaccel", "/kglobalaccel", "org.kde.KGlobalAccel",
                method, signature, *map(str, values))


def qt_key(letter):
    return QT_MODS | ord(letter.upper())


def key_owner(letter):
    """Component that already uses Meta+Ctrl+Alt+letter ('' if free or unknown)."""
    try:
        found = re.findall(r'"([^"]*)"', _accel("action", "i", qt_key(letter)))
    except (OSError, subprocess.SubprocessError):
        return ""
    return found[0] if found else ""


# ---------------------------------------------------------------- the table of audio functions
def load():
    """{letter: {"target": "mic" or sink name, "op": ..., "label": device name}}"""
    try:
        with open(TABLE, encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if k in LETTERS and len(k) == 1 and valid_entry(v)}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def valid_entry(e):
    if not isinstance(e, dict):
        return False
    if e.get("target") == LAUNCH:
        value = e.get("value")
        return (e.get("op") in dict(LAUNCH_KINDS) and isinstance(value, str) and bool(value.strip())
                and len(value) <= (6000 if e.get("op") == "multi" else 2000)
                and not any(ch in value for ch in "\n\r\0")
                and isinstance(e.get("label", ""), str))
    step = e.get("step")
    return (e.get("op") in dict(OPS) and (e.get("target") == MIC or bool(SAFE_NAME.match(str(e.get("target")))))
            and (e.get("target") != OTHER or valid_pair(e.get("pair")))
            and (step is None or valid_step(step)) and isinstance(e.get("snap", False), bool))


def valid_step(step):
    return isinstance(step, int) and not isinstance(step, bool) and STEP_RANGE[0] <= step <= STEP_RANGE[1]


def identity(e):
    """What a function does (its display name does not count)."""
    return (e["target"], e["op"], tuple(e.get("pair") or ()), e.get("value"), e.get("step"),
            bool(e.get("snap")))


def locked():
    """Letters the program must never use (e.g. because a program has its own shortcut there)."""
    try:
        with open(LOCKS, encoding="utf-8") as f:
            return {x for x in json.load(f) if isinstance(x, str) and len(x) == 1 and x in LETTERS}
    except (OSError, ValueError, TypeError):
        return set()


def set_locked(letters):
    os.makedirs(os.path.dirname(LOCKS), exist_ok=True)
    with open(LOCKS + ".tmp", "w", encoding="utf-8") as f:
        json.dump(sorted(set(letters) & set(LETTERS)), f)
    os.replace(LOCKS + ".tmp", LOCKS)


def usable(letter):
    """Not locked by the user and not used by another KDE shortcut."""
    return letter not in locked() and key_owner(letter) in ("", COMPONENT)


def conflicts(letters):
    """{letter: owner} of the letters that must not be used any more; owner None = locked by the user."""
    out, blocked = {}, locked()
    for letter in sorted(letters):
        if letter in blocked:
            out[letter] = None
        else:
            owner = key_owner(letter)
            if owner not in ("", COMPONENT):
                out[letter] = owner
    return out


def move_functions(letters, in_use=()):
    """Give the functions on these letters new ones. Returns {old: new}; the caller has to update the
    key actions. Raises ValueError (and changes nothing) if there is no usable combination left."""
    table, mapping = load(), {}
    for old in sorted(letters):
        if old not in table:
            continue
        new = _free_letter(table, set(in_use) | set(letters) | set(mapping.values()))
        table[new] = table.pop(old)
        mapping[old] = new
    save(table)
    return mapping


def remap(actions, mapping):
    """Change the letters of key actions (in place) according to {old: new}."""
    for action in actions:
        letter = letter_of(action)
        if letter in mapping:
            action.chords[0].usage = c.KEYS[mapping[letter]]


def _free_letter(table, in_use):
    free = [x for x in LETTERS if x not in table and usable(x)] or \
        [x for x in LETTERS if x not in in_use and usable(x)]            # never take someone's shortcut
    if not free:
        raise ValueError(T("Keine freie Tastenkombination mehr."))
    return free[0]


def export_functions(actions):
    """The functions behind these key actions, for backups and library files."""
    table = load()
    return {x: table[x] for x in sorted({letter_of(a) for a in actions} - {None}) if x in table}


def adopt_functions(functions, actions, in_use=()):
    """Take over the functions of a backup or library file and adjust `actions` (changed in place) to
    the letters used on this PC. A function this PC already knows keeps its letter."""
    if not isinstance(functions, dict) or not functions:
        return
    table, mapping = load(), {}
    for old, entry in functions.items():
        if not (isinstance(old, str) and len(old) == 1 and old in LETTERS and valid_entry(entry)):
            continue
        letter = next((x for x, e in table.items() if identity(e) == identity(entry) and x not in locked()), None)
        if letter is None:
            busy = set(in_use) | set(mapping.values())
            letter = old if old not in table and usable(old) else _free_letter(table, busy)
            table[letter] = dict(entry)
        mapping[old] = letter
    save(table)
    for action in actions:
        letter = letter_of(action)
        if letter in mapping and mapping[letter] != letter:
            action.chords[0].usage = c.KEYS[mapping[letter]]


def steps_of(value):
    """Value of a "multi" function -> [(kind, value, name)]. Raises ValueError."""
    try:
        steps = [(str(s[0]), str(s[1]), str(s[2]) if len(s) > 2 else "") for s in json.loads(value)]
    except (ValueError, TypeError, IndexError, KeyError):
        raise ValueError(T("Bitte etwas eingeben.")) from None
    if not 1 <= len(steps) <= MAX_STEPS or any(k not in dict(STEP_KINDS) for k, _, _ in steps):
        raise ValueError(T("Bitte 1 bis {n} Aktionen angeben.").format(n=MAX_STEPS))
    return steps


def pack_steps(steps):
    return json.dumps([[k, v, name] for k, v, name in steps], ensure_ascii=False, separators=(",", ":"))


def normalize_step(kind, value, name=""):
    if kind == "wait":
        text = str(value).strip().replace(",", ".")
        if not re.match(r"^\d{1,2}(\.\d)?$", text) or not 0 < float(text) <= MAX_WAIT:
            raise ValueError(T("Warten: Sekunden zwischen 0,1 und {n}.").format(n=MAX_WAIT))
        return kind, text, ""
    value = normalize_value(kind, value)
    if any(ch in value for ch in "\n\r\0"):
        raise ValueError(T("Bitte etwas eingeben."))
    return kind, value, name or launch_label(kind, value)


def step_text(kind, value, name=""):
    """One action in plain words, with its full target."""
    if kind == "wait":
        return T("Warten: {s} Sekunden").format(s=value)
    return f"{T(dict(LAUNCH_KINDS)[kind])}: {mqtt.display_name(value) if kind == 'mqtt' else value}"


def details(e):
    """What a start function does, line by line (shown before anything is added to KDE)."""
    if e["op"] == "mqtt":
        return [mqtt.display_name(e["value"])]
    if e["op"] == "blackscreen":
        return blackscreen.details(e["value"])
    if e["op"] == "multi":
        try:
            return [f"{i}. {step_text(*s)}" for i, s in enumerate(steps_of(e["value"]), 1)]
        except ValueError:
            return [e["value"]]
    return [e["value"]]


def normalize_value(kind, value):
    """Check and tidy up what the user typed. Raises ValueError."""
    value = value.strip()
    if kind == "blackscreen":
        return blackscreen.value(*blackscreen.parse(value or blackscreen.TOGGLE))
    if not value:
        raise ValueError(T("Bitte etwas eingeben."))
    if kind == "multi":
        return pack_steps([normalize_step(*s) for s in steps_of(value)])
    if kind == "mqtt":
        value = " ".join(value.split())
        if len(value) > 40 or not value.isprintable():
            raise ValueError(T("Name für Home Assistant: höchstens 40 Zeichen."))
    if kind == "url" and "://" not in value and not value.startswith("mailto:"):
        if re.match(r"^[A-Za-z][\w+.-]*:(?!\d)", value):         # "javascript:..." and the like ("host:8080" is fine)
            raise ValueError(T("Das ist keine gültige Webadresse."))
        value = "https://" + value
    if kind == "url" and not re.match(r"^((https?|file|ftp|steam)://\S+|mailto:\S+)$", value):
        raise ValueError(T("Das ist keine gültige Webadresse."))
    if kind == "folder":
        value = os.path.expanduser(value)
        if not os.path.isdir(value):
            raise ValueError(T("Diesen Ordner gibt es nicht."))
    return value


def launch_label(kind, value, name=""):
    if kind == "mqtt":                          # the same name as in Home Assistant
        return mqtt.display_name(value)
    if kind == "blackscreen":
        return blackscreen.label(value)
    if name:
        return name
    if kind == "multi":
        return " + ".join(s[2] for s in steps_of(value) if s[0] != "wait")[:40] or T("Mehrere Aktionen")
    if kind == "url":
        return re.sub(r"^\w+://(www\.)?", "", value).rstrip("/")[:40]
    if kind == "folder":
        return os.path.basename(value.rstrip("/")) or value
    if kind == "program":
        return os.path.basename(value).removesuffix(".desktop")
    return value[:40]


def letter_for_launch(kind, value, name="", in_use=()):
    value = normalize_value(kind, value)
    entry = {"target": LAUNCH, "op": kind, "value": value, "label": launch_label(kind, value, name)}
    if not valid_entry(entry):
        raise ValueError(T("Bitte etwas eingeben."))
    table = load()
    for letter, e in table.items():
        if identity(e) == identity(entry) and letter not in locked():
            if name and e.get("label") != entry["label"]:
                e["label"] = entry["label"]
                save(table)
            return letter
    letter = _free_letter(table, in_use)
    table[letter] = entry
    save(table)
    return letter


def programs():
    """[(name, path of its .desktop file)] of the installed programs, as in the application menu."""
    home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    dirs = [home] + (os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    dirs += [os.path.join(home, "flatpak/exports/share"), "/var/lib/flatpak/exports/share"]
    found, seen = [], set()
    for d in dirs:
        folder = os.path.join(d, "applications")
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            continue
        for n in names:
            if not n.endswith(".desktop") or n in seen:
                continue
            seen.add(n)                                        # the first folder wins, like in the menu
            try:
                with open(os.path.join(folder, n), encoding="utf-8", errors="replace") as f:
                    main = f.read().split("\n[Desktop Action")[0]
            except OSError:
                continue
            keys = dict(line.split("=", 1) for line in main.splitlines() if "=" in line)
            if keys.get("Type") != "Application" or keys.get("NoDisplay") == "true" or keys.get("Hidden") == "true":
                continue
            label = keys.get(f"Name[{i18n.LANG}]") or keys.get("Name")
            if label:
                found.append((label, os.path.join(folder, n)))
    return sorted(found, key=lambda x: x[0].lower())


def save(table):
    os.makedirs(os.path.dirname(TABLE), exist_ok=True)
    with open(TABLE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(sorted(table.items())), f, indent=1, ensure_ascii=False)
    os.replace(TABLE + ".tmp", TABLE)


def action_for(letter):
    return c.Action(c.KIND_KEYS, chords=[c.Chord(list(MODS), c.KEYS[letter])])


def letter_of(action):
    """Letter of a macropad action that has the reserved form, or None."""
    if action.kind != c.KIND_KEYS or len(action.chords) != 1:
        return None
    chord = action.chords[0]
    name = c.KEY_NAME.get(chord.usage, "")
    return name if sorted(chord.mods) == sorted(MODS) and len(name) == 1 and name in LETTERS else None


def valid_pair(pair):
    return (isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] != pair[1]
            and all(isinstance(x, str) and SAFE_NAME.match(x) for x in pair))


def set_pair(pair):
    """All "other output" functions use the same two outputs. Returns True if something changed."""
    table, changed = load(), False
    for e in table.values():
        if e["target"] == OTHER and e["pair"] != list(pair):
            e["pair"], changed = list(pair), True
    if changed:
        save(table)
    return changed


def other_of(default, first, second):
    """The output of the pair that is not the active one (the first one if neither is active)."""
    return second if default == first else first


def letter_for(target, op, label, in_use=(), pair=None, step=None, snap=False):
    """Letter for this audio function; a new one is taken if needed. step: percent for louder/quieter
    (None = the general step)."""
    if op not in ("up", "down") or not valid_step(step):
        step = None
    snap = bool(snap) and op in ("up", "down")
    if target != MIC and not SAFE_NAME.match(target):
        raise ValueError(T("Dieses Audio-Gerät hat einen nicht unterstützten Namen."))
    if target == MIC and op == "default":
        raise ValueError(T("Beim Mikrofon gibt es nur lauter, leiser und stumm."))
    if target == OTHER:
        if op == "default":
            raise ValueError(T("Für die andere Ausgabe gibt es nur lauter, leiser und stumm."))
        if not valid_pair(pair):
            raise ValueError(T("Bitte zwei verschiedene Ausgaben wählen."))
        set_pair(pair)
    table = load()
    for letter, e in table.items():
        if e["target"] == target and e["op"] == op and e.get("step") == step \
                and bool(e.get("snap")) == snap and letter not in locked():
            return letter
    letter = _free_letter(table, in_use)
    table[letter] = {"target": target, "op": op, "label": label}
    if step:
        table[letter]["step"] = step
    if snap:
        table[letter]["snap"] = True
    if target == OTHER:
        table[letter]["pair"] = list(pair)
    save(table)
    return letter


def short_name(label):
    words = [w for w in label.split() if w.lower() not in ("gaming", "audio", "analog", "stereo", "-")]
    return " ".join(words[:3])


def entry_name(e):
    if e["target"] == LAUNCH:
        kind, label = T(dict(LAUNCH_KINDS)[e["op"]]), e.get("label") or e["value"]
        return label if label.startswith(kind) else f"{kind}: {label}"        # no "Black screen: Black screen"
    if e["target"] == OTHER:
        name = T("Andere Ausgabe")
    else:
        name = T("Mikro") if e["target"] == MIC else T("Standard-Ausgabe") if e["target"] == DEFAULT_SINK \
            else short_name(e.get("label") or e["target"])
    step = f" {e['step']} %" if e.get("step") else ""
    snap = f" ({T('einrasten')})" if e.get("snap") else ""
    return f"{name} {T(dict(OPS)[e['op']])}{step}{snap}"


def describe(action):
    """Text for a key if it is one of the audio functions, else None."""
    letter = letter_of(action)
    e = load().get(letter) if letter else None
    return entry_name(e) if e else None


def outputs():
    """[(sink name, description)] of the audio outputs that exist right now."""
    try:
        text = _run("pactl", "list", "sinks")
    except (OSError, subprocess.SubprocessError):
        return []
    return [(n, d) for n, d in zip(re.findall(r"^\s+Name: (.+)$", text, re.M),
                                   re.findall(r"^\s+Description: (.+)$", text, re.M)) if SAFE_NAME.match(n)]


# ---------------------------------------------------------------- the KDE side
def command(e):
    mic, op, step = e["target"] == MIC, e["op"], e.get("step") or volume_step()
    kind, name = ("source", "@DEFAULT_SOURCE@") if mic else ("sink", e["target"])
    if op == "mute":
        return ["pactl", f"set-{kind}-mute", name, "toggle"]
    if op == "default":
        return ["pactl", f"set-default-{kind}", name]
    return ["pactl", f"set-{kind}-volume", name, ("+" if op == "up" else "-") + f"{step}%"]


def volume_step():
    """Percent per press or knob step, as set in the program (STEP if not set)."""
    try:
        value = int(stored_settings.load_settings().get("volume_step", STEP))
    except (TypeError, ValueError):
        return STEP
    return min(max(value, STEP_RANGE[0]), STEP_RANGE[1])


def knob_steps():
    """Percent per step for louder/quieter on each knob, as set in the program."""
    found = stored_settings.load_settings().get("knob_steps")
    found = found if isinstance(found, list) else []
    return [found[k] if k < len(found) and valid_step(found[k]) else volume_step() for k in range(c.N_KNOBS)]


def set_knob_step(knob, value):
    steps = knob_steps()
    steps[knob] = min(max(int(value), STEP_RANGE[0]), STEP_RANGE[1])
    stored_settings.save_setting("knob_steps", steps)
    return steps


def knob_snap():
    """Per knob: louder/quieter snap to multiples of its step."""
    found = stored_settings.load_settings().get("knob_snap")
    found = found if isinstance(found, list) else []
    return [k < len(found) and found[k] is True for k in range(c.N_KNOBS)]


def set_knob_snap(knob, on):
    snap = knob_snap()
    snap[knob] = bool(on)
    stored_settings.save_setting("knob_snap", snap)
    return snap


def set_volume_step(value):
    """Store the step; KDE's own volume keys (the media keys) get the same step."""
    value = min(max(int(value), STEP_RANGE[0]), STEP_RANGE[1])
    stored_settings.save_setting("volume_step", value)
    if shutil.which("kwriteconfig6"):
        try:
            _run("kwriteconfig6", "--file", "plasmaparc", "--group", "General", "--key", "VolumeStep",
                 "--notify", str(value))
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("KDE-Lautstärkeschritt: %s", e)
    return value


def exec_line(e):
    """Exec= line of one function: KDE calls this script (path quoted), which also shows the overlay."""
    if e["target"] == LAUNCH:
        # What gets started is part of the line the user confirmed, not read from our table later on.
        # base64 keeps any text out of the syntax of the .desktop file.
        value = base64.urlsafe_b64encode(e["value"].encode()).decode().rstrip("=")
        return f'python3 -B "{SCRIPT}" start {e["op"]} {value}'.replace("%", "%%")
    args = [OTHER, e["op"], *e["pair"]] if e["target"] == OTHER else ["run", e["op"], e["target"]]
    if e.get("step"):
        args.append(str(e["step"]))
    if e.get("snap"):
        args.append("snap")
    return " ".join(["python3", "-B", f'"{SCRIPT}"', *args]).replace("%", "%%")


def _step_arg(step):
    if step is None:
        return None
    if not step.isdigit() or not valid_step(int(step)):
        raise SystemExit("step: 1..20")
    return int(step)


def run_other(op, first, second, step=None, snap=None):
    """Called by KDE: change the output of the pair that is not active."""
    if op not in ("up", "down", "mute") or not valid_pair([first, second]) or snap not in (None, "snap"):
        raise SystemExit("usage: macropad_kde.py other up|down|mute OUTPUT_A OUTPUT_B [STEP [snap]]")
    if step == "snap":
        step, snap = None, "snap"
    apply_op(op, other_of(_run("pactl", "get-default-sink").strip(), first, second), _step_arg(step), snap == "snap")


def run_one(op, target, step=None, snap=None):
    """Called by KDE for one fixed output or the microphone."""
    if op not in dict(OPS) or not (target == MIC or SAFE_NAME.match(target)) or (target == MIC and op == "default") \
            or snap not in (None, "snap"):
        raise SystemExit("usage: macropad_kde.py run up|down|mute|default OUTPUT|mic [STEP [snap]]")
    if step == "snap":                              # without a step of its own: the general one
        step, snap = None, "snap"
    apply_op(op, target, _step_arg(step), snap == "snap")


def start_command(kind, value):
    """The command that starts a launch function, as an independent unit of the user session
    (otherwise the started program would end together with this script)."""
    if kind == "program":
        inner = ["gio", "launch", value]
    elif kind == "blackscreen":
        inner = ["python3", "-B", paths.BLACKSCREEN_SCRIPT, *blackscreen.arguments(value)]
    elif kind in ("url", "folder"):
        inner = ["xdg-open", value]
    else:
        inner = ["sh", "-c", value]                           # the user's own command line
    return ["systemd-run", "--user", "--collect", "--quiet", "--property=KillMode=process", "--", *inner]


def bind_inputs(cfg, in_use=()):
    """A Home Assistant key always reports its own position: after moving, copying or loading, give
    every such key the function that belongs to where it is now. Changes cfg in place."""
    table = load()
    for layer, actions in cfg.items():
        for i, action in enumerate(actions):
            e = table.get(letter_of(action))
            if not e or e.get("target") != LAUNCH or e.get("op") != "mqtt":
                continue
            ident = mqtt.input_id(layer, i + 1)
            if e["value"] != ident:
                actions[i] = action_for(letter_for_launch("mqtt", ident, "", in_use))
                table = load()


def trigger_names(table):
    """The Home Assistant triggers these entries use, also inside keys with several actions."""
    names = []
    for e in table.values():
        if e.get("target") != LAUNCH:
            continue
        try:
            steps = steps_of(e["value"]) if e["op"] == "multi" else [(e["op"], e["value"], "")]
        except ValueError:
            continue
        names += [value for kind, value, _ in steps if kind == "mqtt"]
    return sorted(set(names))


def _start(kind, value):
    if kind != "mqtt":
        _run(*start_command(kind, value))
        return
    try:
        mqtt.fire(value)
    except mqtt.MqttError as e:                 # nobody sees a terminal: show it on the screen
        try:
            _osd("showText", "ss", "dialog-warning", f"Home Assistant: {e}")
        except (OSError, subprocess.SubprocessError):
            pass
        raise


def run_start(kind, encoded):
    if kind not in dict(LAUNCH_KINDS):
        raise SystemExit("unknown kind")
    value = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)).decode()
    if kind == "mqtt":
        from vbmacropad.homeassistant import lock as macropad_listen
        if macropad_listen.listening():
            return                              # the service reports this key, with all kinds of presses
    if kind != "multi":
        try:
            _start(kind, value)
        except mqtt.MqttError as e:
            log.error("MQTT: %s", e)
            raise SystemExit(str(e)) from None
        return
    failed = 0
    for step_kind, step_value, _ in steps_of(value):
        if step_kind == "wait":
            time.sleep(min(MAX_WAIT, float(step_value)))
            continue
        try:                                          # one broken action must not stop the others
            _start(step_kind, step_value)
        except (OSError, subprocess.SubprocessError) as e:
            failed += 1
            log.error("Aktion %s %s: %s", step_kind, step_value, e)
        time.sleep(STEP_GAP)
    if failed:
        raise SystemExit(f"{failed} action(s) failed")


def current_volume(target):
    """Set volume in percent (the loudest channel), regardless of mute."""
    kind, name = ("source", "@DEFAULT_SOURCE@") if target == MIC else ("sink", target)
    found = re.findall(r"(\d+)%", _run("pactl", f"get-{kind}-volume", name))
    if not found:
        raise ValueError("no volume")
    return max(map(int, found))


def snapped(current, op, step, maximum=MAX_VOLUME):
    """The next multiple of `step` above (op "up") or below `current`, within 0..maximum."""
    value = (current // step + 1) * step if op == "up" else (current - 1) // step * step
    return min(max(value, 0), maximum)


def _active_volume(target):
    """Volume of `target` if it is the active output, else None. Plasma shows its own overlay whenever
    the volume of the active output changes (not for muting, the microphone or other outputs)."""
    try:
        if target == MIC or _run("pactl", "get-default-sink").strip() != target:
            return None
        return current_volume(target)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def apply_op(op, target, step=None, snap=False):
    step = step or volume_step()
    if target == DEFAULT_SINK:                  # by name, so that the overlay can say which one it is
        target = _run("pactl", "get-default-sink").strip()
        unmute = op in ("up", "down")           # like KDE's volume keys, which these functions replace
    else:
        unmute = False
    args = command({"target": target, "op": op, "step": step})
    before = _active_volume(target) if op in ("up", "down") else None
    if snap and op in ("up", "down"):
        args[-1] = f"{snapped(current_volume(target), op, step)}%"
    elif op == "up":                    # pactl itself would happily go to 150 % and more: set a capped value
        args[-1] = f"{min(MAX_VOLUME, current_volume(target) + step)}%"
    _run(*args)
    if unmute:
        _run("pactl", "set-sink-mute", target, "0")
    try:                                        # the overlay is only information: never fail because of it
        if before is not None and current_volume(target) != before:
            return                              # Plasma shows this change itself: no second overlay
        show_overlay(op, target)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        log.warning("Einblendung: %s", e)


def volume_percent(target):
    """Current volume of an output or the microphone; 0 while muted."""
    kind, name = ("source", "@DEFAULT_SOURCE@") if target == MIC else ("sink", target)
    if "yes" in _run("pactl", f"get-{kind}-mute", name).lower():
        return 0
    return current_volume(target)


def _osd(method, signature, *values):
    _run("busctl", "--user", "call", "org.kde.plasmashell", "/org/kde/osdService", "org.kde.osdService",
         method, signature, *map(str, values))


def show_overlay(op, target):
    """The same on-screen display Plasma shows for its own volume keys."""
    if target == MIC:
        _osd("microphoneVolumeChanged", "i", volume_percent(target))
        return
    label = dict(outputs()).get(target, target)
    if op == "default":
        _osd("showText", "ss", "audio-volume-high", label)
        return
    percent = volume_percent(target)
    level = "muted" if percent == 0 else "low" if percent < 34 else "medium" if percent < 67 else "high"
    _osd("mediaPlayerVolumeChanged", "iss", percent, label, f"audio-volume-{level}")


def desktop_file(table):
    """Content of the .desktop file. In Exec lines a '%' has to be written as '%%'."""
    ids = [f"key-{x}" for x in sorted(table)]
    # Not marked as a "command" (X-KDE-GlobalAccel-CommandShortcut): for those the shortcut settings of
    # Plasma show command lines instead of the names of the actions.
    lines = ["[Desktop Entry]", "Type=Application", f"Name={TITLE}", f'Exec=python3 -B "{GUI}"',
             "Icon=vbestlife-macropad", "NoDisplay=true", "StartupNotify=false",
             "Actions=" + "".join(i + ";" for i in ids)]
    for letter in sorted(table):
        label = entry_name(table[letter]).replace("\n", " ")
        lines += ["", f"[Desktop Action key-{letter}]", f"Name={label}",
                  "Exec=" + exec_line(table[letter])]
    return "\n".join(lines) + "\n"


def installed():
    """Letters that are currently entered in KDE."""
    try:
        with open(os.path.join(APPS, COMPONENT), encoding="utf-8") as f:
            return set(re.findall(r"^\[Desktop Action key-(\w)\]$", f.read(), re.M))
    except OSError:
        return set()


def pending(table):
    """True if KDE does not yet have exactly these entries."""
    try:
        with open(os.path.join(APPS, COMPONENT), encoding="utf-8") as f:
            return f.read() != desktop_file(table) if table else True
    except OSError:
        return bool(table)


def _forget_component():
    """Unregister every action KDE knows for our entry, including its hidden "_launch" action.
    As long as one is left, KDE keeps the old version of the entry in memory and silently ignores
    actions that were added later."""
    path = "/component/" + re.sub(r"[^A-Za-z0-9]", "_", COMPONENT)
    try:
        names = re.findall(r'"([^"]*)"', _run("busctl", "--user", "call", "org.kde.kglobalaccel", path,
                                              "org.kde.kglobalaccel.Component", "shortcutNames", "s", "default"))
    except (OSError, subprocess.SubprocessError):
        return                                                # KDE does not know the entry
    for name in names:
        try:
            _accel("unregister", "ss", COMPONENT, name)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("KDE abmelden %s: %s", name, e)


def install(table):
    """Make KDE's entry match the table. Only our own entry is touched. Raises on errors."""
    if not table:
        remove()
        return
    remove()                                     # always start fresh, see _forget_component()
    os.makedirs(APPS, exist_ok=True)
    with open(os.path.join(APPS, COMPONENT), "w", encoding="utf-8") as f:
        f.write(desktop_file(table))
    _run("kbuildsycoca6")
    # KDE reloads its program list in the background. Registering too early creates an entry that
    # knows the shortcuts but not the commands behind them: the keys then do nothing.
    time.sleep(RELOAD_WAIT)
    for letter in sorted(table):
        ident = (4, COMPONENT, f"key-{letter}", TITLE, entry_name(table[letter]))
        _accel("doRegister", "as", *ident)
        _accel("setShortcutKeys", "asa(ai)u", *ident, 1, 4, qt_key(letter), 0, 0, 0, FLAGS_PRESENT_NO_AUTOLOAD)
    log.info("KDE-Kurzbefehle eingetragen: %d", len(table))


def remove():
    """Remove our entry from KDE."""
    _forget_component()
    try:
        os.remove(os.path.join(APPS, COMPONENT))
    except FileNotFoundError:
        pass
    else:
        _run("kbuildsycoca6")
    log.info("KDE-Kurzbefehle entfernt")


def main():
    macropad_log.setup()                        # keys run this without a terminal: keep a record
    if sys.argv[1:] == ["remove"]:
        remove()
    elif len(sys.argv) in (5, 6, 7) and sys.argv[1] == OTHER:
        run_other(*sys.argv[2:])
    elif len(sys.argv) in (4, 5, 6) and sys.argv[1] == "run":
        run_one(*sys.argv[2:])
    elif len(sys.argv) == 4 and sys.argv[1] == "start":
        run_start(*sys.argv[2:])
    else:
        sys.exit(__doc__)


core_actions.NAMES["function"] = describe
