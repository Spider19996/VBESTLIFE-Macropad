/*
 * Custom firmware for the VBESTLIFE macropad (JieLi AC632N / BD19). USB only, no Bluetooth.
 * USB protocol: docs/PROTOCOL.md. Building and flashing: firmware/README.md.
 */
#ifndef MACROPAD_H
#define MACROPAD_H

#include "typedef.h"

/* ---- Device ------------------------------------------------------------ */
#define MP_KEYS             25      /* key IDs 1..25: 16 keys, 3 knobs x 3 */
#define MP_LAYERS           9       /* 1..3 always exist, 4..9 are extra (9 = 3 rounds of the 3 layer LEDs) */
#define MP_LEDS             16
#define MP_REC_LEN          58      /* record of a key: key, kind, sub, count, 18 x 3 */
#define MP_MAX_ENTRIES      18
#define MP_BTN_KEY          26      /* key ID of the layer button (extension) */

/* extension: layer function as a key assignment. sub = kind, entry[0][2] = layer 1..9 */
#define MP_KIND_LAYER       0x10
enum { MP_LAYER_NEXT = 1, MP_LAYER_PREV, MP_LAYER_GOTO, MP_LAYER_HOLD };

/* answer to 03 FB FB FB: keys, knobs, protocol level (16, 3, 11 - what the programs expect) */
#define MP_INFO_KEYS        16
#define MP_INFO_KNOBS       3
#define MP_INFO_FW          11

/* ---- Record of a key (like the assignment message, without 03 FD and without the layer) */
struct mp_rec {
    u8 key;
    u8 kind;            /* 0 off, 1 keyboard, 2 media, 3 mouse, 5 sequence with pauses */
    u8 sub;
    u8 count;
    u8 entry[MP_MAX_ENTRIES][3];   /* pause high, pause low, value */
};

/* ---- Extra storage (macropad_extra.c) --------------------------------- */
#define MP_POOL_PART        464
#define MP_POOL_PARTS       4
#define MP_POOL_SIZE        (MP_POOL_PART * MP_POOL_PARTS)
#define MP_MAX_MORE         54      /* entries of an extra entry (long macros) */
#define MP_HOLD_DEFAULT     40      /* 10 ms ticks */
#define MP_DOUBLE_DEFAULT   25
enum {
    MP_X_HOLD = 1,      /* hold the key down */
    MP_X_DOUBLE,        /* two short presses */
    MP_X_COMBO,         /* together with key arg */
    MP_X_TURNED,        /* turning while the knob is pressed (key = left or right) */
    MP_X_MORE,          /* continuation of the key sequence of the normal assignment */
    MP_X_OPTIONS,       /* sub: bit 0 repeat, bit 1 on/off; arg: interval in 10 ms */
};
#define MP_OPT_REPEAT       1
#define MP_OPT_TOGGLE       2
void mp_extra_load(void);
void mp_extra_reset(void);
void mp_extra_stage(const u8 *report);          /* 03 F4 01 ... (in the interrupt) */
int  mp_extra_commit(void);
int  mp_extra_read(int off, u8 *out, int max);
const u8 *mp_extra_find(u8 layer, u8 key, u8 trigger, int arg);
const u8 *mp_extra_combo(u8 layer, u8 key, int partner);
u8 mp_extra_hold_ticks(void);
u8 mp_extra_double_ticks(void);
void mp_keys_release_all(void);                 /* release everything, drop gestures (macropad_keys.c) */
u8 mp_key_latched(u8 key);                      /* key 1..16 is latched (with on/off) */

/* ---- Light modes ------------------------------------------------------- */
enum {
    MP_LIGHT_OFF = 0,
    MP_LIGHT_STATIC,    /* every key in its colour */
    MP_LIGHT_PRESSED,   /* only the pressed key, fading */
    MP_LIGHT_CROSS,     /* cross wave from the pressed key */
    MP_LIGHT_NEON,      /* colour gradient, LED by LED */
    MP_LIGHT_WAVE,      /* colour gradient as a wave across the columns */
    /* extension */
    MP_LIGHT_BREATHE,   /* all in their colour, slowly brighter and darker */
    MP_LIGHT_RIPPLE,    /* ring from the pressed key */
    MP_LIGHT_REACT,     /* all dim, the pressed one bright and slowly back */
    MP_LIGHT_TWINKLE,   /* random keys twinkle */
    MP_LIGHT_COMET,     /* light with a tail runs along a snake line */
    MP_LIGHT_RAIN,      /* drops fall through the columns */
    MP_LIGHT_CYCLE,     /* all together through the colour wheel */
    MP_LIGHT_HEAT,      /* heat map: pressed often = red */
    MP_LIGHT_LAST = MP_LIGHT_HEAT,
    MP_LIGHT_COUNT,
};

/* ---- Settings per effect (03 F8 with number 64 + effect * 8 + field) --- */
enum {
    MP_FX_SPEED,        /* 1..10, 0 = general speed */
    MP_FX_SIZE,         /* 1..10, 0 = 5: tail, width, density ... depending on the effect */
    MP_FX_BRIGHT,       /* percent 5..100, 0 = 100 */
    MP_FX_COLOR,        /* 0 key colours, 1 one colour, 2 rainbow */
    MP_FX_R, MP_FX_G, MP_FX_B,
    MP_FX_REVERSE,      /* 1 = other direction */
    MP_FX_COUNT
};
#define MP_SET_FX_BASE      64

/* Latching keys (on/off, MP_OPT_TOGGLE): while a key is latched, its LED stays lit. The settings
 * use the slot of the effect "off" (numbers 64..71), which needs none of its own, so no new storage
 * format: MP_FX_COLOR 0 white, 1 chosen colour (MP_FX_R/G/B); MP_FX_BRIGHT percent (0 = 100);
 * MP_FX_REVERSE 1 = no display. All 0 = white, full brightness, on. */
#define MP_LATCH_FX         MP_LIGHT_OFF

/* ---- syscfg IDs (storage slots in flash) ------------------------------- */
#define MP_CFG_DEVTYPE      2       /* 3 bytes */
#define MP_CFG_LIGHT_MODE   4       /* 3 bytes, mode per layer */
#define MP_CFG_LAYER1       6       /* layer n: IDs 6+4n .. 9+4n (464, 464, 464, 58 bytes) */
#define MP_CFG_COLORS       18      /* 144 bytes: layers 1..3 x 16 x R, G, B */
#define MP_CFG_LAYER4       19      /* layers 4..8: IDs 19+4(n-4) .. 22+4(n-4); layer 9 shares those of layer 8 */
#define MP_CFG_COLORS_EXT   39      /* 240 bytes: colours of layers 4..8 */
#define MP_CFG_MODES_EXT    40      /* 5 bytes: light mode of layers 4..8 */
#define MP_CFG_LAYER_MASK   41      /* 2 bytes (up to v23: 1): bit n = layer n+1 enabled */
#define MP_CFG_BUTTON       48      /* 8 records: assignment of the layer button per layer (464 bytes) */
#define MP_CFG_EFFECTS      49      /* MP_LIGHT_COUNT x MP_FX_COUNT bytes: settings per effect */
#define MP_CFG_SETTINGS     43      /* MP_SET_STORED bytes: general settings 0..39 */
#define MP_CFG_SETTINGS2    44      /* 62 bytes: settings 40..43, then the layer button of layer 9 (up to v23:
                                     * 1 byte = layer LEDs) */
#define MP_SET_STORED       40
int mp_cfg_write(u16 id, void *buf, u16 len);   /* syscfg_write, on "full" a second time after cleaning up */

/* ---- Settings that can be changed without flashing (03 F8) ------------ */
enum {
    MP_SET_BOOT_ANIM = 0,           /* boot animation: 0 off, 1 on */
    MP_SET_ANIM_STEP,               /* ticks (10 ms) per step: 2 (fast) .. 30 (slow) */
    MP_SET_ANIM_TAIL,               /* afterglow in steps: 0..6 */
    MP_SET_ANIM_PATTERN,            /* 0 diagonal, 1 columns, 2 rows, 3 from the centre, 4 key by key */
    MP_SET_ANIM_COLOR,              /* 0 key colours, 1 one colour, 2 rainbow */
    MP_SET_ANIM_BRIGHT,             /* brightness in percent: 5..100 */
    MP_SET_IDLE_SEC,                /* seconds until idle, stored as 100 + s; anything else = 0
                                     * (the slot still holds small values from versions up to v27) */
    MP_SET_KNOBS,                   /* 100 + 8 * acceleration 0..3 */
    MP_SET_ANIM_R, MP_SET_ANIM_G, MP_SET_ANIM_B,    /* colour for "one colour" */
    MP_SET_ANIM_RUNS,               /* runs across the keys, alternately back and forth: 1..10 (0 = 2) */
    MP_SET_BRIGHT = 12,             /* overall brightness in percent: 5..100 (0 = 100) */
    MP_SET_FLASH,                   /* show the layer colour on change, in 0.1 s (0 = off) */
    MP_SET_SPEED,                   /* speed of the light effects: 1..10 (0 = 5, as before) */
    MP_SET_IDLE,                    /* LEDs off after this many minutes without input (0 = never) */
    MP_SET_LAYER_RGB = 16,          /* 9 x R, G, B: colour per layer (16..42) */
    MP_SET_INDICATOR = 43,          /* layer LEDs: 0 while the layer button is held, 1 off, 2 always on (experimental) */
    MP_SET_COUNT = 44
};
extern u8 mp_settings[MP_SET_COUNT];
extern u8 mp_fx[][MP_FX_COUNT];      /* per effect */

/* ---- Shared state ------------------------------------------------------ */
extern struct mp_rec mp_keys[MP_LAYERS][MP_KEYS];
extern u8 mp_light_mode[MP_LAYERS];
extern u8 mp_colors[MP_LAYERS][MP_LEDS][3];
extern u8 mp_layer;                 /* active layer 0..8 */
extern u16 mp_layer_mask;           /* enabled layers, never 0 */
extern struct mp_rec mp_button[MP_LAYERS];  /* layer button */

/* macropad_config.c */
void mp_config_load(void);
void mp_config_rx(const u8 *report);   /* a complete 65-byte packet from the report ID on */
void mp_config_tick(void);             /* every 10 ms: delayed saving */

/* macropad_keys.c */
void mp_keys_init(void);
void mp_keys_tick(void);               /* every 10 ms */

/* macropad_led.c */
void mp_led_init(void);
void mp_led_start_anim(void);          /* wave across the keys: there and back */
void mp_led_preview(u8 seconds, u8 mode, const u8 *rgb);   /* show an effect without saving (0 s = end) */
void mp_led_layer_flash(void);         /* briefly show the active layer in its colour */
void mp_led_activity(void);            /* input: restart the idle time */
void mp_led_refresh(void);             /* redraw after changed effect settings */
void mp_led_live(u8 op, u8 key, u8 r, u8 g, u8 b, u8 ttl, u8 sleeps);   /* colours from the PC, without saving (03 F9) */
void mp_led_tick(void);                /* every 10 ms */
void mp_led_key_pressed(u8 key);       /* key ID 1..16 */
void mp_led_show_layer(u8 layer);      /* show the light message of this layer */
void mp_set_layer(u8 layer);                            /* activate and report enabled layer 0..8 */
void mp_report_layer(void);                             /* 03 F6 active(1..9) count mask_lo build mask_hi release */
void mp_report_key(u8 key, u8 pressed);                 /* 03 F7 key pressed layer - only while requested */

/* macropad_usb.c */
void mp_usb_init(void);
int  mp_usb_send_keyboard(const u8 *report8);    /* report 1: modifiers, 0, 6 keys */
int  mp_usb_send_mouse(const u8 *report4);       /* report 2: buttons, X, Y, wheel */
int  mp_usb_send_media(u16 usage);               /* Report 5 */
int  mp_usb_send_config(const u8 *report65);     /* report 3, from the report ID on */

#endif
