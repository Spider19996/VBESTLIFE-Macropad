/*
 * Eigene Firmware fuer das VBESTLIFE-Makropad (JieLi AC632N / BD19). Nur USB, kein Bluetooth.
 * USB-Protokoll: docs/PROTOCOL.md. Bauen und flashen: firmware/README.md.
 */
#ifndef MACROPAD_H
#define MACROPAD_H

#include "typedef.h"

/* ---- Geraet ------------------------------------------------------------ */
#define MP_KEYS             25      /* Tasten-IDs 1..25: 16 Tasten, 3 Knoepfe x 3 */
#define MP_LAYERS           9       /* 1..3 gibt es immer, 4..9 sind die zusaetzlichen (9 = 3 Runden der 3 Ebenen-LEDs) */
#define MP_LEDS             16
#define MP_REC_LEN          58      /* Datensatz einer Taste: key, kind, sub, count, 18 x 3 */
#define MP_MAX_ENTRIES      18
#define MP_BTN_KEY          26      /* Tasten-ID der Ebenentaste (Erweiterung) */

/* Erweiterung: Ebenen-Funktion als Tastenbelegung. sub = Art, entry[0][2] = Ebene 1..8 */
#define MP_KIND_LAYER       0x10
enum { MP_LAYER_NEXT = 1, MP_LAYER_PREV, MP_LAYER_GOTO, MP_LAYER_HOLD };

/* Antwort auf 03 FB FB FB: Tasten, Knoepfe, Protokollstand (16, 3, 11 - so erwarten es die Programme) */
#define MP_INFO_KEYS        16
#define MP_INFO_KNOBS       3
#define MP_INFO_FW          11

/* ---- Datensatz einer Taste (wie die Belegungs-Nachricht, ohne 03 FD und ohne Ebene) */
struct mp_rec {
    u8 key;
    u8 kind;            /* 0 aus, 1 Tastatur, 2 Medien, 3 Maus, 5 Folge mit Pausen */
    u8 sub;
    u8 count;
    u8 entry[MP_MAX_ENTRIES][3];   /* Pause hoch, Pause tief, Wert */
};

/* ---- Zusatzspeicher (macropad_extra.c) -------------------------------- */
#define MP_POOL_PART        464
#define MP_POOL_PARTS       4
#define MP_POOL_SIZE        (MP_POOL_PART * MP_POOL_PARTS)
#define MP_MAX_MORE         54      /* Eintraege eines Zusatzeintrags (lange Makros) */
#define MP_HOLD_DEFAULT     40      /* 10-ms-Takte */
#define MP_DOUBLE_DEFAULT   25
enum {
    MP_X_HOLD = 1,      /* Taste gedrueckt halten */
    MP_X_DOUBLE,        /* zweimal kurz */
    MP_X_COMBO,         /* zusammen mit Taste arg */
    MP_X_TURNED,        /* Drehen bei gedruecktem Knopf (Taste = links oder rechts) */
    MP_X_MORE,          /* Fortsetzung der Tastenfolge der normalen Belegung */
    MP_X_OPTIONS,       /* sub: Bit 0 wiederholen, Bit 1 ein/aus; arg: Abstand in 10 ms */
};
#define MP_OPT_REPEAT       1
#define MP_OPT_TOGGLE       2
void mp_extra_load(void);
void mp_extra_reset(void);
void mp_extra_stage(const u8 *report);          /* 03 F4 01 ... (im Interrupt) */
int  mp_extra_commit(void);
int  mp_extra_read(int off, u8 *out, int max);
const u8 *mp_extra_find(u8 layer, u8 key, u8 trigger, int arg);
const u8 *mp_extra_combo(u8 layer, u8 key, int partner);
u8 mp_extra_hold_ticks(void);
u8 mp_extra_double_ticks(void);
void mp_keys_release_all(void);                 /* alles loslassen, Gesten verwerfen (macropad_keys.c) */
u8 mp_key_latched(u8 key);                      /* Taste 1..16 ist (mit Ein/Aus) eingerastet */

/* ---- Lichtmodi --------------------------------------------------------- */
enum {
    MP_LIGHT_OFF = 0,
    MP_LIGHT_STATIC,    /* jede Taste in ihrer Farbe */
    MP_LIGHT_PRESSED,   /* nur die gedrueckte Taste, verblasst */
    MP_LIGHT_CROSS,     /* Kreuz-Welle von der gedrueckten Taste */
    MP_LIGHT_NEON,      /* Farbverlauf, LED fuer LED */
    MP_LIGHT_WAVE,      /* Farbverlauf als Welle ueber die Spalten */
    /* Erweiterung */
    MP_LIGHT_BREATHE,   /* alle in ihrer Farbe, langsam heller und dunkler */
    MP_LIGHT_RIPPLE,    /* Ring von der gedrueckten Taste */
    MP_LIGHT_REACT,     /* alle schwach, die gedrueckte hell und langsam zurueck */
    MP_LIGHT_TWINKLE,   /* zufaellige Tasten funkeln */
    MP_LIGHT_COMET,     /* Licht mit Schweif laeuft in Schlangenlinie */
    MP_LIGHT_RAIN,      /* Tropfen fallen durch die Spalten */
    MP_LIGHT_CYCLE,     /* alle gemeinsam durch den Farbkreis */
    MP_LIGHT_HEAT,      /* Waermekarte: oft gedrueckt = rot */
    MP_LIGHT_LAST = MP_LIGHT_HEAT,
    MP_LIGHT_COUNT,
};

/* ---- Einstellungen je Effekt (03 F8 mit Nummer 64 + Effekt * 8 + Feld) --- */
enum {
    MP_FX_SPEED,        /* 1..10, 0 = allgemeines Tempo */
    MP_FX_SIZE,         /* 1..10, 0 = 5: Schweif, Breite, Dichte ... je nach Effekt */
    MP_FX_BRIGHT,       /* Prozent 5..100, 0 = 100 */
    MP_FX_COLOR,        /* 0 Tastenfarben, 1 eine Farbe, 2 Regenbogen */
    MP_FX_R, MP_FX_G, MP_FX_B,
    MP_FX_REVERSE,      /* 1 = andere Richtung */
    MP_FX_COUNT
};
#define MP_SET_FX_BASE      64

/* Einrastende Tasten (Ein/Aus, MP_OPT_TOGGLE): solange eine Taste eingerastet ist, leuchtet ihre LED dauerhaft. Die
 * Einstellungen liegen auf dem Platz des Effekts "Aus" (Nummern 64..71), der keine eigenen braucht, also ohne neues
 * Speicherformat: MP_FX_COLOR 0 weiss, 1 gewaehlte Farbe (MP_FX_R/G/B); MP_FX_BRIGHT Prozent (0 = 100);
 * MP_FX_REVERSE 1 = keine Anzeige. Alles 0 = weiss, volle Helligkeit, an. */
#define MP_LATCH_FX         MP_LIGHT_OFF

/* ---- syscfg-IDs (Speicherplaetze im Flash) ----------------------------- */
#define MP_CFG_DEVTYPE      2       /* 3 Bytes */
#define MP_CFG_LIGHT_MODE   4       /* 3 Bytes, Modus je Ebene */
#define MP_CFG_LAYER1       6       /* Ebene n: IDs 6+4n .. 9+4n (464, 464, 464, 58 Bytes) */
#define MP_CFG_COLORS       18      /* 144 Bytes: Ebenen 1..3 x 16 x R, G, B */
#define MP_CFG_LAYER4       19      /* Ebenen 4..8: IDs 19+4(n-4) .. 22+4(n-4); Ebene 9 liegt mit in denen der Ebene 8 */
#define MP_CFG_COLORS_EXT   39      /* 240 Bytes: Farben der Ebenen 4..8 */
#define MP_CFG_MODES_EXT    40      /* 5 Bytes: Lichtmodus der Ebenen 4..8 */
#define MP_CFG_LAYER_MASK   41      /* 2 Bytes (bis v23: 1): Bit n = Ebene n+1 eingeschaltet */
#define MP_CFG_BUTTON       48      /* 8 Datensaetze: Belegung der Ebenentaste je Ebene (464 Bytes) */
#define MP_CFG_EFFECTS      49      /* MP_LIGHT_COUNT x MP_FX_COUNT Bytes: Einstellungen je Effekt */
#define MP_CFG_SETTINGS     43      /* MP_SET_STORED Bytes: allgemeine Einstellungen 0..39 */
#define MP_CFG_SETTINGS2    44      /* 62 Bytes: Einstellungen 40..43, dann die Ebenentaste der Ebene 9 (bis v23:
                                     * 1 Byte = Ebenen-LEDs) */
#define MP_SET_STORED       40
int mp_cfg_write(u16 id, void *buf, u16 len);   /* syscfg_write, bei "voll" nach Aufraeumen ein zweites Mal */

/* ---- Einstellungen, ohne Flashen aenderbar (03 F8) ---------------------- */
enum {
    MP_SET_BOOT_ANIM = 0,           /* Startanimation: 0 aus, 1 an */
    MP_SET_ANIM_STEP,               /* Takte (10 ms) je Schritt: 2 (schnell) .. 30 (langsam) */
    MP_SET_ANIM_TAIL,               /* Nachleuchten in Schritten: 0..6 */
    MP_SET_ANIM_PATTERN,            /* 0 diagonal, 1 Spalten, 2 Reihen, 3 von der Mitte, 4 Taste fuer Taste */
    MP_SET_ANIM_COLOR,              /* 0 Tastenfarben, 1 eine Farbe, 2 Regenbogen */
    MP_SET_ANIM_BRIGHT,             /* Helligkeit in Prozent: 5..100 */
    MP_SET_IDLE_SEC,                /* Sekunden zur Ruhezeit, gespeichert als 100 + s; anderes = 0
                                     * (der Platz enthaelt noch kleine Werte aus Versionen bis v27) */
    MP_SET_KNOBS,                   /* 100 + 8 * Beschleunigung 0..3 */
    MP_SET_ANIM_R, MP_SET_ANIM_G, MP_SET_ANIM_B,    /* Farbe fuer "eine Farbe" */
    MP_SET_ANIM_RUNS,               /* Laeufe ueber die Tasten, abwechselnd hin und her: 1..10 (0 = 2) */
    MP_SET_BRIGHT = 12,             /* Gesamthelligkeit in Prozent: 5..100 (0 = 100) */
    MP_SET_FLASH,                   /* Ebenenfarbe beim Wechsel zeigen, in 0,1 s (0 = aus) */
    MP_SET_SPEED,                   /* Tempo der Lichteffekte: 1..10 (0 = 5, wie bisher) */
    MP_SET_IDLE,                    /* LEDs aus nach so vielen Minuten ohne Eingabe (0 = nie) */
    MP_SET_LAYER_RGB = 16,          /* 9 x R, G, B: Farbe je Ebene (16..42) */
    MP_SET_INDICATOR = 43,          /* Ebenen-LEDs: 0 beim Halten der Ebenentaste, 1 aus, 2 dauerhaft (experimentell) */
    MP_SET_COUNT = 44
};
extern u8 mp_settings[MP_SET_COUNT];
extern u8 mp_fx[][MP_FX_COUNT];      /* je Effekt */

/* ---- Gemeinsamer Zustand ----------------------------------------------- */
extern struct mp_rec mp_keys[MP_LAYERS][MP_KEYS];
extern u8 mp_light_mode[MP_LAYERS];
extern u8 mp_colors[MP_LAYERS][MP_LEDS][3];
extern u8 mp_layer;                 /* aktive Ebene 0..7 */
extern u16 mp_layer_mask;           /* eingeschaltete Ebenen, nie 0 */
extern struct mp_rec mp_button[MP_LAYERS];  /* Ebenentaste */

/* macropad_config.c */
void mp_config_load(void);
void mp_config_rx(const u8 *report);   /* ein komplettes 65-Byte-Paket ab Report-ID */
void mp_config_tick(void);             /* alle 10 ms: verzoegertes Speichern */

/* macropad_keys.c */
void mp_keys_init(void);
void mp_keys_tick(void);               /* alle 10 ms */

/* macropad_led.c */
void mp_led_init(void);
void mp_led_start_anim(void);          /* Welle ueber die Tasten: hin und zurueck */
void mp_led_preview(u8 seconds, u8 mode, const u8 *rgb);   /* Effekt zeigen, ohne zu speichern (0 s = Ende) */
void mp_led_layer_flash(void);         /* aktive Ebene kurz in ihrer Farbe zeigen */
void mp_led_activity(void);
void mp_led_refresh(void);             /* nach geaenderten Effekt-Einstellungen neu zeichnen */
            /* Eingabe: Ruhezeit neu beginnen */
void mp_led_live(u8 op, u8 key, u8 r, u8 g, u8 b, u8 ttl);   /* Farben vom PC, ohne Speichern (03 F9) */
void mp_led_tick(void);                /* alle 10 ms */
void mp_led_key_pressed(u8 key);       /* Tasten-ID 1..16 */
void mp_led_show_layer(u8 layer);      /* Lichtnachricht dieser Ebene anzeigen */
void mp_set_layer(u8 layer);                            /* eingeschaltete Ebene 0..7 aktivieren und melden */
void mp_report_layer(void);
void mp_report_key(u8 key, u8 pressed);               /* 03 F7 Taste gedrueckt Ebene - nur solange angefordert */                             /* 03 F6 aktiv(1..8) Anzahl Maske */

/* macropad_usb.c */
void mp_usb_init(void);
int  mp_usb_send_keyboard(const u8 *report8);    /* Report 1: Modifier, 0, 6 Tasten */
int  mp_usb_send_mouse(const u8 *report4);       /* Report 2: Tasten, X, Y, Rad */
int  mp_usb_send_media(u16 usage);               /* Report 5 */
int  mp_usb_send_config(const u8 *report65);     /* Report 3, ab Report-ID */

#endif
