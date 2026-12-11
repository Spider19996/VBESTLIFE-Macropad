"""The core: what a macropad configuration is. Keys, actions, messages. No files, no device, no Qt.

All formats are described in docs/PROTOCOL.md.
"""
from vbmacropad.core import actions, config, constants, keys, protocol
from vbmacropad.core.constants import LATCH_DEFAULTS, LATCH_MIN_BUILD, PC_LIGHT_MIN_BUILD, LATCH_NUMBERS, MAX_LONG, POOL_SIZE, CMD_EXTRA, SETTING_KNOBS, CHIP, CMD_SYSTEM, FLASH_SIZE, SYSTEM_FIELDS, SYSTEM_PROBE, IDLE_MARK, INDICATOR_MODES, MAX_IDLE, SETTING_IDLE_SECONDS, ANIM_DEFAULTS, ANIM_NUMBERS, BASE_LAYERS, BASIC_LIGHT_MODES, BUTTON_KEY, CMD_BIND, CMD_LAYER, CMD_LIGHT_WRITE, CMD_LIVE, CMD_QUERY, CMD_READ, CMD_SETTING, COMMIT, CONFIG_DESC_START, FX_BASE, FX_DEFAULTS, FX_FIELDS, FX_HAS_COLOR, FX_HAS_REVERSE, FX_HAS_SPEED, FX_SIZE_LABEL, KIND_KEYS, KIND_LAYER, KIND_MEDIA, KIND_MOUSE, KIND_NONE, LAYER_OPS, LIGHT, LIGHT_MODES, LIGHT_MODE_NAMES, LIGHT_MODE_TIPS, LIGHT_NUMBERS, MAX_DELAY, MAX_ENTRIES, MAX_LAYERS, MIN_FIRMWARE, MSG_LEN, N_BUTTONS, N_KEYS, N_KNOBS, N_LEDS, OFF_COUNT, OFF_ENTRIES, OFF_KEY, OFF_KIND, OFF_LAYER, OFF_SUB, OWN_COLOR_MODES, REPORT_ID, SETTING_ANIM_SPEED, SETTING_BOOT_ANIM, SETTING_LAYER_RGB, USB_ID, USB_PID, USB_VID, VERSION
from vbmacropad.core.keys import ALIASES, KEYS, KEY_NAME, MEDIA, MEDIA_BY_NAME, MEDIA_GROUPS, MEDIA_LABEL, MICROPHONE, MIC_BY_NAME, MODIFIERS, MODIFIER_NAME, MODIFIER_ORDER, MOUSE_ACTIONS, MOUSE_BY_NAME, MOUSE_MODS, SHORTCUT_GROUPS, SPECIAL_KEYS, _DISPLAY_DE, _DISPLAY_EN, display_key, key_label, key_short
from vbmacropad.core.actions import mic_action, mic_of, Action, Chord, _DE, _DE_ALTGR, _US, _signed, chords_to_text, parse_action, parse_chord, text_to_chords
from vbmacropad.core.protocol import decode, decode_light, encode, encode_light, lights_from_json, lights_to_json, message, same_binding, send_order
from vbmacropad.core.config import config_from_json, config_to_json, copy_action, diff, empty_config, factory_action, factory_layer, set_layer_count


def __getattr__(name):
    """c.LAYERS follows the connected macropad (see set_layer_count)."""
    if name == "LAYERS":
        return config.LAYERS
    raise AttributeError(name)
