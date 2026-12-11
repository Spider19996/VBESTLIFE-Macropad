"""Protocol numbers, light effects and the layout of the device."""



VERSION = "1.2.0"

USB_VID, USB_PID = 0x514C, 0x8850

USB_ID = "514c:8850"

REPORT_ID = 0x03

MSG_LEN = 64                                   # payload bytes after the report ID

CONFIG_DESC_START = bytes.fromhex("0600ff0901a1018503")

# commands (byte 1 of a message)
CMD_QUERY, CMD_BIND, CMD_READ = 0xFB, 0xFD, 0xFA

COMMIT = bytes([0xFD, 0xFE, 0xFF])

CMD_SETTING, SETTING_BOOT_ANIM = 0xF8, 0         # extension: 03 F8 <0 read, 1 write, 2 play> <number> <value>

# start animation: name -> setting number ("speed" = time per step in units of 10 ms)
ANIM_NUMBERS = {"enabled": 0, "speed": 1, "tail": 2, "pattern": 3, "color": 4, "bright": 5,
                "red": 8, "green": 9, "blue": 10, "runs": 11}      # runs: crossings, alternating direction

SETTING_ANIM_SPEED = ANIM_NUMBERS["speed"]

# light settings stored on the device ("flash": layer colour shown on switching, in 0.1 s; "idle": minutes)
LIGHT_NUMBERS = {"bright": 12, "flash": 13, "speed": 14, "idle": 15, "indicator": 43}
INDICATOR_MODES = [("hold", "beim Halten der Ebenentaste"), ("off", "aus"), ("always", "dauerhaft (experimentell)")]
SETTING_IDLE_SECONDS, IDLE_MARK = 6, 100       # seconds on top of "idle", stored as 100 + s (custom firmware)
MAX_IDLE = 255 * 60 + 59

SETTING_LAYER_RGB = 16                           # MAX_LAYERS x r, g, b (16..42)

CMD_LIVE = 0xF9                                  # extension: 03 F9 <0 clear all, 1 set, 2 clear> key r g b ttl

ANIM_DEFAULTS = {"enabled": 1, "speed": 10, "tail": 3, "pattern": 0, "color": 2, "bright": 100, "runs": 2,
                 "red": 255, "green": 255, "blue": 255}

CMD_SYSTEM = 0xF5                              # extension (custom firmware): memory, clock, uptime
CMD_LAYER = 0xF6                               # extension, not every firmware: 03 F6 <0 = ask, 1..3 = switch>

CMD_LIGHT_WRITE, LIGHT = 0xFE, 0xB0            # lighting: 03 FE B0 <layer 0..2> <mode> 16 x RGB

LIGHT_MODES = tuple(range(14))                 # mode numbers (above 5: custom firmware only)

LIGHT_MODE_NAMES = ["Aus", "Dauerhaft an", "Nur gedrückte Taste", "Umgebung beim Drücken",
                    "Neon-Effekt", "Wellen-Effekt"]

# additional effects of the custom firmware
BASIC_LIGHT_MODES = 6

LIGHT_MODE_NAMES += ["Atmen", "Wasserwelle", "Hervorheben", "Funkeln", "Komet", "Regen", "Farbwechsel",
                     "Wärmekarte"]

LIGHT_MODE_TIPS = [
    "Alle LEDs sind aus.", "Jede Taste leuchtet in ihrer Farbe.", "Nur die gedrückte Taste leuchtet und verblasst.",
    "Von der gedrückten Taste breitet sich ein Kreuz aus.", "Farbverlauf, der durch alle Tasten wandert.",
    "Farbverlauf als Welle über die Spalten.", "Alle Tasten werden langsam heller und dunkler.",
    "Ein Ring breitet sich von der gedrückten Taste aus.",
    "Alle Tasten leuchten schwach, die gedrückte hell.", "Zufällige Tasten funkeln auf.",
    "Ein Licht mit Schweif läuft in Schlangenlinie.", "Tropfen fallen durch die Spalten.",
    "Alle Tasten wechseln gemeinsam die Farbe.", "Oft gedrückte Tasten werden von Blau zu Rot."]

OWN_COLOR_MODES = (0, 4, 5, 12, 13)            # these ignore the key colours

# settings per effect, stored on the macropad (custom firmware): setting 64 + mode * 8 + field
FX_BASE = 64

FX_FIELDS = {"speed": 0, "size": 1, "bright": 2, "color": 3, "red": 4, "green": 5, "blue": 6, "reverse": 7}

# keys with "on/off" light up while they are on (firmware build 34 and newer): the settings sit on the place of the
# effect "off" (mode 0), which has none of its own: setting 64 + field. All 0 = white, full brightness, on.
LATCH_NUMBERS = {"bright": FX_BASE + 2, "color": FX_BASE + 3, "red": FX_BASE + 4, "green": FX_BASE + 5,
                 "blue": FX_BASE + 6, "off": FX_BASE + 7}      # color: 0 white, 1 own colour; off: 1 = no light
LATCH_DEFAULTS = {"bright": 0, "color": 0, "red": 255, "green": 255, "blue": 255, "off": 0}
LATCH_MIN_BUILD = 34

# 03 F9 3 = the PC is being used, 03 F9 4 .. ttl = LEDs off for ttl seconds (firmware build 35 and newer)
PC_LIGHT_MIN_BUILD = 35

FX_DEFAULTS = {"speed": 0, "size": 0, "bright": 0, "color": 0, "red": 255, "green": 255, "blue": 255, "reverse": 0}

FX_HAS_SPEED = (3, 4, 5, 6, 7, 8, 9, 10, 11, 12)

FX_HAS_COLOR = (1, 2, 3, 6, 7, 8, 9, 10, 11)

FX_HAS_REVERSE = (4, 5, 10, 11)

FX_SIZE_LABEL = {2: "Nachleuchten:", 3: "Spur (ab 4 bleibt sie stehen):", 4: "Farbabstand:", 5: "Farbabstand:",
                 6: "Tiefe:", 7: "Ringbreite:", 8: "Grundhelligkeit:", 9: "Wie viele Funken:",
                 10: "Schweiflänge:", 11: "Schweiflänge:", 13: "Wie lange die Wärme bleibt:"}          # index = mode number

N_LEDS = 16                                    # one colour per key

# the chip of this macropad
CHIP = "JieLi AC632N (BD19), 32 Bit"
FLASH_SIZE = 512 * 1024                        # inside the chip
SYSTEM_FIELDS = ("ram_total", "heap_total", "free_pages", "program", "clock", "uptime", "probe_pages",
                 "save_errors", "save_error_id")      # the last two from firmware v17 on (older: 0)
SYSTEM_PROBE = 1024                            # bytes the firmware occupies to find out the page size
MIN_FIRMWARE = 10                              # older firmware uses another layout (not supported)

# layout of the 4x4 + 3 knobs model
BASE_LAYERS = 3                                # layers of the normal firmware

MAX_LAYERS = 9                                 # highest number the custom firmware can have

N_BUTTONS, N_KNOBS = 16, 3

N_KEYS = N_BUTTONS + 3 * N_KNOBS               # key IDs 1..25

MAX_DELAY = 6000                               # ms pause before a step (longer ones are untested)

MAX_ENTRIES = 18                               # entries per bind message
MAX_LONG = MAX_ENTRIES + 54                    # longest key sequence: the rest goes into the extra memory
POOL_SIZE = 4 * 464                            # bytes of the extra memory (custom firmware)
CMD_EXTRA = 0xF4                               # read / write the extra memory
SETTING_KNOBS = 7                              # 100 + 8 * acceleration 0..3

KIND_NONE, KIND_KEYS, KIND_MEDIA, KIND_MOUSE = 0, 1, 2, 3

# extension (needs firmware support): a key switches layers
KIND_LAYER = 0x10

LAYER_OPS = {"next": 1, "prev": 2, "goto": 3, "hold": 4}

BUTTON_KEY = 26                                # key ID of the layer button itself (extension)

OFF_KEY, OFF_LAYER, OFF_KIND, OFF_SUB, OFF_COUNT, OFF_ENTRIES = 2, 3, 4, 5, 6, 7
