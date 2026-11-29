/*
 * Makropad: Belegung, Beleuchtung, Speicherung und Konfigurationsprotokoll (Report 3).
 *
 * Nachrichten (Byte 0 = Report-ID 3), siehe docs/PROTOCOL.md:
 *   03 FB FB FB              Abfrage -> 03 FB 10 03 0B
 *   03 FD key layer kind ... Taste belegen (key 1..25, layer 1..8)
 *   03 FD FE FF              Belegung speichern
 *   03 FA n 00 layer         n Datensaetze der Ebene zuruecklesen -> je 03 FA key layer kind sub count ...
 *   03 FE B0 layer mode RGB  Beleuchtung (layer 0..2) setzen
 *   03 FA B0 layer           Beleuchtung zuruecklesen
 *   03 EF EF                 Bootloader (USB-Update)
 *   03 ED ED                 alle Einstellungen auf Werkszustand
 *
 * Der USB-Empfang laeuft im Interrupt. Dort werden nur Datensaetze im RAM geaendert;
 * alles, was antwortet oder in den Flash schreibt, wird fuer mp_config_tick() vorgemerkt.
 */
#include "system/includes.h"
#include "system/malloc.h"
#include "app_config.h"
#include "macropad.h"
#include "device/vm.h"
#include "macropad_version.h"
#include "asm/gpio.h"

#if CONFIG_APP_MACROPAD

struct mp_rec mp_keys[MP_LAYERS][MP_KEYS];
u8 mp_light_mode[MP_LAYERS];
u8 mp_colors[MP_LAYERS][MP_LEDS][3];
u8 mp_layer;
u16 mp_layer_mask = 0x07;
struct mp_rec mp_button[MP_LAYERS];
/* Werkswerte: Animation an, 100 ms, Nachleuchten 3, diagonal, Regenbogen, 100 %, (2 alte), weiss, hin und zurueck */
static const u8 settings_default[MP_SET_COUNT] = {
    1, 10, 3, 0, 2, 100, 0, 0, 255, 255, 255, 2,        /* Startanimation */
    100, 8, 5, 0,                                       /* Helligkeit, Ebenenanzeige 0,8 s, Tempo, Ruhe: nie */
    255, 0, 0,   0, 255, 0,   0, 0, 255,   255, 200, 0, /* Ebenenfarben 1..4 */
    255, 0, 255, 0, 255, 255, 255, 90, 0,  255, 255, 255,   /* 5..8 */
    160, 0, 255,                                        /* 9 */
    0,                                                  /* Ebenen-LEDs: beim Halten */
};
u8 mp_settings[MP_SET_COUNT];
u8 mp_fx[MP_LIGHT_COUNT][MP_FX_COUNT];  /* alles 0 = Standard */

static volatile u16 dirty_layers;       /* Bit n: Ebene n+1 geaendert, beim Commit speichern (9 Ebenen: 16 Bit) */
static volatile u8 button_dirty;
static volatile u16 report_ticks;           /* > 0: Tastendruecke an den PC melden (so lange noch) */
static u32 uptime_ticks;                    /* Takte (10 ms) seit dem Start */
static u8 preview_msg[2 + MP_LEDS * 3];     /* Sekunden, Modus, Farben */
static volatile u8 preview_pending;
static volatile u8 commit_pending;
static volatile u8 light_save_delay;    /* Ticks bis zum Speichern der Beleuchtung */
static volatile s8 light_show_layer = -1;

/* Warteschlange fuer Anfragen, die eine Antwort brauchen (nur die ersten Bytes) */
#define Q_LEN 8
static u8 q_buf[Q_LEN][6];
static volatile u8 q_head, q_tail;

extern void go_mask_usb_updata(void);

/* ---- Werkszustand ------------------------------------------------------ */
/* Tastenfarben im Werkszustand: der Farbkreis in 16 gleichen Schritten, auf allen Ebenen gleich */
static const u8 factory_colors[MP_LEDS][3] = {
    {0xff, 0x00, 0x00}, {0xff, 0x60, 0x00}, {0xff, 0xbf, 0x00}, {0xdf, 0xff, 0x00},
    {0x80, 0xff, 0x00}, {0x20, 0xff, 0x00}, {0x00, 0xff, 0x40}, {0x00, 0xff, 0x9f},
    {0x00, 0xff, 0xff}, {0x00, 0x9f, 0xff}, {0x00, 0x40, 0xff}, {0x20, 0x00, 0xff},
    {0x80, 0x00, 0xff}, {0xdf, 0x00, 0xff}, {0xff, 0x00, 0xbf}, {0xff, 0x00, 0x60},
};
static void rec_default(struct mp_rec *r, u8 key)
{
    memset(r, 0, sizeof(*r));           /* Werkszustand: nicht belegt (kind 0) */
    r->key = key;
}

static void button_default(struct mp_rec *r)
{
    memset(r, 0, sizeof(*r));
    r->key = MP_BTN_KEY;
    r->kind = MP_KIND_LAYER;
    r->sub = MP_LAYER_NEXT;             /* wie bisher: naechste Ebene */
    r->count = 1;
}

static void defaults(void)
{
    memset(mp_fx, 0, sizeof(mp_fx));
    for (int l = 0; l < MP_LAYERS; l++) {
        button_default(&mp_button[l]);
    }
    memcpy(mp_settings, settings_default, sizeof(mp_settings));
    for (int l = 0; l < MP_LAYERS; l++) {
        for (int k = 0; k < MP_KEYS; k++) {
            rec_default(&mp_keys[l][k], k + 1);
        }
        mp_light_mode[l] = MP_LIGHT_CROSS;      /* Voreinstellung: Kreuz-Welle */
        memcpy(mp_colors[l], factory_colors, sizeof(factory_colors));
    }
}

/* ---- Flash (syscfg) ---------------------------------------------------- */
#define BUTTON_LEN  (8 * sizeof(struct mp_rec))     /* Eintrag 48: Ebenentaste der Ebenen 1..8 (464 Bytes) */
#define AUX_LEN     (MP_SET_COUNT - MP_SET_STORED + sizeof(struct mp_rec))
static u32 save_errors, save_error_id;  /* fehlgeschlagene Schreibvorgaenge seit dem Start (Meldung in 03 F5) */

static void save_failed(u16 id, int ret)
{
    save_errors++;
    save_error_id = id | ((u32)(u16)ret << 16);     /* untere 16 Bit: Eintrag, obere: Rueckgabewert */
}

/*
 * Alle Schreibzugriffe auf den Flash-Speicher (VM): er haengt jede neue Fassung eines Eintrags an und raeumt alte
 * erst bei vm_check_all() auf. Das ruft das SDK sonst im Stromsparen auf, das hier aus ist; ohne Aufraeumen meldet er
 * nach wenigen KiB "voll" (VM_WRITE_OVERFLOW). Dann einmal aufraeumen und neu schreiben.
 */
int mp_cfg_write(u16 id, void *buf, u16 len)
{
    int r = syscfg_write(id, buf, len);
    if (r != len) {
        vm_check_all(0);
        r = syscfg_write(id, buf, len);
    }
    if (r != len) {
        save_failed(id, r);
    }
    return r;
}

/*
 * Ebene n liegt in 4 Eintraegen (IDs 6+4n .. 9+4n bzw. 19+4(n-4) ..). Der Flash-Speicher fasst nur etwa 11 KiB, darum
 * kompakt: je belegter Taste key, kind, sub, count und count x 3 Bytes, in Stuecken zu 464 Bytes auf die 4 Eintraege
 * verteilt; ungenutzte Eintraege enthalten nur ein Byte 0.
 *   LAYER_MAGIC  (Ebenen 1..7): C5, Anzahl, 0, Datensaetze
 *   GROUP_MAGIC  (Ebenen 8 und 9 gemeinsam in den Eintraegen der Ebene 8; die IDs 45..47 behaelt das SDK nicht ueber
 *                einen Neustart): C6, Laenge A (2 Bytes), A = Anzahl + Datensaetze der Ebene 8, B = dasselbe fuer Ebene 9
 * Alte Fassung (bis v20): immer 464, 464, 464, 58 Bytes = 25 x 58, wird beim Laden erkannt und neu gespeichert.
 */
#define LAYER_MAGIC 0xC5
#define GROUP_MAGIC 0xC6
#define LAYER_PART  464
#define GROUP_FIRST 7                   /* Ebene 8 (Index 7) und Ebene 9 (Index 8) teilen sich die Eintraege */
static u8 layer_blob[4 * LAYER_PART];
static u16 part_len[MP_LAYERS][4];      /* zuletzt gespeicherte Laenge je Eintrag (0 = unbekannt) */
static u16 layer_migrate;               /* Bit n: Ebene n+1 liegt noch im alten Format */
static s8 group_second = -1;            /* Ladeergebnis der Ebene 9 (aus dem gemeinsamen Eintrag) */

static u16 layer_id(int layer, int part)
{
    if (layer > GROUP_FIRST) {
        layer = GROUP_FIRST;
    }
    return (layer < 3 ? MP_CFG_LAYER1 + 4 * layer : MP_CFG_LAYER4 + 4 * (layer - 3)) + part;
}

/* Anzahl und Datensaetze einer Ebene nach out (hoechstens room Bytes); Laenge oder -1, wenn es nicht passt */
static int build_records(int layer, u8 *out, int room)
{
    int n = 0, len = 1;
    for (int k = 0; k < MP_KEYS; k++) {
        const struct mp_rec *r = &mp_keys[layer][k];
        if (!r->kind && !r->count) {
            continue;                   /* nicht belegt: wird nicht gespeichert */
        }
        u8 c = r->count > MP_MAX_ENTRIES ? MP_MAX_ENTRIES : r->count;
        if (len + 4 + 3 * c > room) {
            return -1;
        }
        u8 *p = out + len;
        p[0] = k + 1;
        p[1] = r->kind;
        p[2] = r->sub;
        p[3] = c;
        memcpy(p + 4, r->entry, 3 * c);
        len += 4 + 3 * c;
        n++;
    }
    out[0] = n;
    return len;
}

/* Gegenstueck: n Datensaetze ab p (len Bytes) in die Ebene; 0 oder -1 */
static int parse_records(int layer, int n, const u8 *p, int len)
{
    for (int k = 0; k < MP_KEYS; k++) {
        rec_default(&mp_keys[layer][k], k + 1);
    }
    int at = 0;
    for (; n > 0; n--) {
        if (at + 4 > len) {
            return -1;
        }
        const u8 *q = p + at;
        u8 key = q[0], c = q[3];
        if (key < 1 || key > MP_KEYS || c > MP_MAX_ENTRIES || at + 4 + 3 * c > len) {
            return -1;
        }
        struct mp_rec *rec = &mp_keys[layer][key - 1];
        rec->kind = q[1];
        rec->sub = q[2];
        rec->count = c;
        memcpy(rec->entry, q + 4, 3 * c);
        at += 4 + 3 * c;
    }
    return 0;
}

static int layer_save(int layer)
{
    int len;
    if (layer >= GROUP_FIRST) {
        int a = build_records(GROUP_FIRST, layer_blob + 3, sizeof(layer_blob) - 3);
        int b = a < 0 ? -1 : build_records(GROUP_FIRST + 1, layer_blob + 3 + a, sizeof(layer_blob) - 3 - a);
        if (b < 0) {
            save_failed(layer_id(layer, 0), -1);    /* zusammen zu gross (fast lauter lange Makros) */
            return -1;
        }
        layer_blob[0] = GROUP_MAGIC;
        layer_blob[1] = a & 0xFF;
        layer_blob[2] = a >> 8;
        len = 3 + a + b;
        layer = GROUP_FIRST;
    } else {
        int a = build_records(layer, layer_blob + 2, sizeof(layer_blob) - 2);
        layer_blob[0] = LAYER_MAGIC;
        layer_blob[1] = layer_blob[2];      /* Anzahl an Stelle 1, Datensaetze ab 3 */
        layer_blob[2] = 0;
        len = 2 + a;
    }
    int ret = 0;
    for (int i = 0; i < 4; i++) {
        int at = LAYER_PART * i, plen = len - at;
        plen = plen <= 0 ? 0 : plen > LAYER_PART ? LAYER_PART : plen;
        if (plen) {
            int ok = mp_cfg_write(layer_id(layer, i), layer_blob + at, plen) == plen;
            ret |= !ok;
            part_len[layer][i] = ok ? plen : 0;
        } else if (part_len[layer][i] != 1) {
            u8 zero = 0;
            int ok = mp_cfg_write(layer_id(layer, i), &zero, 1) == 1;
            ret |= !ok;
            part_len[layer][i] = ok;
        }
    }
    return ret ? -1 : 0;
}

/* 0 = geladen, -1 = nichts Brauchbares gespeichert */
static int layer_load(int layer)
{
    if (layer > GROUP_FIRST) {
        return group_second;            /* schon mit Ebene 8 gelesen */
    }
    if (layer == GROUP_FIRST) {
        group_second = -1;
    }
    int r = syscfg_read(layer_id(layer, 0), layer_blob, LAYER_PART);
    if (r == LAYER_PART && layer_blob[0] != LAYER_MAGIC && layer_blob[0] != GROUP_MAGIC) {     /* alte Fassung */
        u8 *p = (u8 *)mp_keys[layer];
        for (int i = 0; i < 4; i++) {
            u16 len = i < 3 ? 464 : 58;
            if (syscfg_read(layer_id(layer, i), p + 464 * i, len) != len) {
                return -1;
            }
        }
        layer_migrate |= BIT(layer);
        return 0;
    }
    if (r < 3 || (layer_blob[0] != LAYER_MAGIC && layer_blob[0] != GROUP_MAGIC)) {
        return -1;
    }
    part_len[layer][0] = r;
    int len = r;
    for (int i = 1; i < 4 && r == LAYER_PART; i++) {
        r = syscfg_read(layer_id(layer, i), layer_blob + len, LAYER_PART);
        if (r <= 0) {
            return -1;
        }
        part_len[layer][i] = r;
        len += r;
    }
    if (layer_blob[0] == LAYER_MAGIC) {
        return parse_records(layer, layer_blob[1], layer_blob + 3, len - 3);   /* Ebene 9 bleibt leer */
    }
    int a = layer_blob[1] | (layer_blob[2] << 8);
    if (layer != GROUP_FIRST || a < 1 || 3 + a + 1 > len) {
        return -1;
    }
    const u8 *b = layer_blob + 3 + a;
    group_second = parse_records(layer + 1, b[0], b + 1, len - 3 - a - 1);
    return parse_records(layer, layer_blob[3], layer_blob + 4, a - 1);
}

static void save_light(void)
{
    mp_cfg_write(MP_CFG_LIGHT_MODE, mp_light_mode, 3);
    mp_cfg_write(MP_CFG_COLORS, mp_colors, 3 * sizeof(mp_colors[0]));
    mp_cfg_write(MP_CFG_MODES_EXT, mp_light_mode + 3, MP_LAYERS - 3);     /* bis v23: 5 Bytes */
    mp_cfg_write(MP_CFG_COLORS_EXT, mp_colors[3], (MP_LAYERS - 3) * sizeof(mp_colors[0]));
}

void mp_config_load(void)
{
    defaults();
    for (int l = 0; l < MP_LAYERS; l++) {
        if (layer_load(l) < 0) {
            for (int k = 0; k < MP_KEYS; k++) {
                rec_default(&mp_keys[l][k], k + 1);
            }
            continue;
        }
        for (int k = 0; k < MP_KEYS; k++) {
            struct mp_rec *r = &mp_keys[l][k];
            if (r->key != k + 1 || r->count > MP_MAX_ENTRIES) {
                rec_default(r, k + 1);      /* unbrauchbarer Datensatz */
            }
        }
    }
    if (syscfg_read(MP_CFG_BUTTON, mp_button, BUTTON_LEN) != BUTTON_LEN) {
        for (int l = 0; l < MP_LAYERS; l++) {
            button_default(&mp_button[l]);
        }
    }
    for (int l = 0; l < MP_LAYERS; l++) {
        if (mp_button[l].key != MP_BTN_KEY || mp_button[l].count > MP_MAX_ENTRIES) {
            button_default(&mp_button[l]);
        }
    }
    u8 modes[MP_LAYERS - 3];
    if (syscfg_read(MP_CFG_LIGHT_MODE, modes, 3) == 3) {
        memcpy(mp_light_mode, modes, 3);
    }
    if (syscfg_read(MP_CFG_MODES_EXT, modes, sizeof(modes)) == sizeof(modes)) {
        memcpy(mp_light_mode + 3, modes, sizeof(modes));
    } else if (syscfg_read(MP_CFG_MODES_EXT, modes, 5) == 5) {
        memcpy(mp_light_mode + 3, modes, 5);           /* bis v23: Ebenen 4..8 */
    }
    for (int l = 0; l < MP_LAYERS; l++) {
        if (mp_light_mode[l] > MP_LIGHT_LAST) {
            mp_light_mode[l] = MP_LIGHT_STATIC;
        }
    }
    syscfg_read(MP_CFG_COLORS, mp_colors, 3 * sizeof(mp_colors[0]));
    if (syscfg_read(MP_CFG_COLORS_EXT, mp_colors[3], (MP_LAYERS - 3) * sizeof(mp_colors[0])) <= 0) {
        syscfg_read(MP_CFG_COLORS_EXT, mp_colors[3], 5 * sizeof(mp_colors[0]));     /* bis v23: Ebenen 4..8 */
    }
    if (syscfg_read(MP_CFG_EFFECTS, mp_fx, sizeof(mp_fx)) != sizeof(mp_fx)) {
        memset(mp_fx, 0, sizeof(mp_fx));
    }
    u8 stored[MP_SET_COUNT];
    if (syscfg_read(MP_CFG_SETTINGS, stored, MP_SET_STORED + 1) == MP_SET_STORED + 1) {
        memcpy(mp_settings, stored, MP_SET_STORED);     /* v4..v15: die Ebenen-LEDs hingen hinten dran */
        mp_settings[MP_SET_INDICATOR] = stored[MP_SET_STORED];
    } else if (syscfg_read(MP_CFG_SETTINGS, stored, MP_SET_STORED) == MP_SET_STORED) {
        memcpy(mp_settings, stored, MP_SET_STORED);
    } else if (syscfg_read(MP_CFG_SETTINGS, stored, 16) == 16) {
        memcpy(mp_settings, stored, 12);    /* bis v28 gespeichert: nur die Startanimation uebernehmen */
    }
    u8 aux[AUX_LEN];
    int r = syscfg_read(MP_CFG_SETTINGS2, aux, sizeof(aux));
    if (r == sizeof(aux)) {
        memcpy(mp_settings + MP_SET_STORED, aux, MP_SET_COUNT - MP_SET_STORED);
        memcpy(&mp_button[8], aux + MP_SET_COUNT - MP_SET_STORED, sizeof(mp_button[8]));
        if (mp_button[8].key != MP_BTN_KEY || mp_button[8].count > MP_MAX_ENTRIES) {
            button_default(&mp_button[8]);
        }
    } else if (r == 1) {
        mp_settings[MP_SET_INDICATOR] = aux[0];         /* v16..v23 */
    }
    u8 mask[2] = {0, 0};
    r = syscfg_read(MP_CFG_LAYER_MASK, mask, 2);
    if (r != 2) {
        r = syscfg_read(MP_CFG_LAYER_MASK, mask, 1);    /* bis v23: 1 Byte */
    }
    mp_layer_mask = (mask[0] | (mask[1] << 8)) & ((1 << MP_LAYERS) - 1);
    if (r <= 0 || !mp_layer_mask) {
        mp_layer_mask = 0x07;
    }
    for (mp_layer = 0; !(mp_layer_mask & BIT(mp_layer)); mp_layer++);    /* erste eingeschaltete Ebene */
    mp_extra_load();
}

/* Einstellungen speichern und aus dem Flash zurueckgelesen pruefen: steht es wirklich dort? */
static u8 save_one(u16 id, const u8 *data, int len)
{
    static u8 check[AUX_LEN > MP_SET_STORED ? AUX_LEN : MP_SET_STORED];   /* Platz fuer den groessten Eintrag (44) */
    int r = mp_cfg_write(id, (void *)data, len);
    u8 ok = r == len && syscfg_read(id, check, len) == len && !memcmp(check, data, len);
    if (r == len && !ok) {
        save_failed(id, 0);                         /* geschrieben, aber anders zurueckgelesen */
    }
    return ok;
}

/* Eintrag 44: Einstellungen 40..43 und die Ebenentaste der Ebene 9 */
static u8 save_aux(void)
{
    static u8 aux[AUX_LEN];
    memcpy(aux, mp_settings + MP_SET_STORED, MP_SET_COUNT - MP_SET_STORED);
    memcpy(aux + MP_SET_COUNT - MP_SET_STORED, &mp_button[8], sizeof(mp_button[8]));
    return save_one(MP_CFG_SETTINGS2, aux, sizeof(aux));
}

static u8 save_settings(void)
{
    u8 a = save_one(MP_CFG_SETTINGS, mp_settings, MP_SET_STORED);
    return save_aux() && a;
}

static void save_buttons(void)
{
    mp_cfg_write(MP_CFG_BUTTON, mp_button, BUTTON_LEN);    /* Ebenen 1..8, die 9. in Eintrag 44 */
    save_aux();
}

static void save_mask(void)
{
    u8 m[2] = {mp_layer_mask & 0xFF, mp_layer_mask >> 8};
    mp_cfg_write(MP_CFG_LAYER_MASK, m, 2);
}

static void factory_reset(void)
{
    defaults();
    for (int l = 0; l < MP_LAYERS; l++) {
        layer_save(l);
    }
    save_buttons();
    mp_cfg_write(MP_CFG_EFFECTS, mp_fx, sizeof(mp_fx));
    mp_extra_reset();
    save_light();
    mp_layer_mask = 0x07;
    save_mask();
    save_settings();
    mp_layer = 0;
    mp_led_show_layer(mp_layer);
}

/* ---- Antworten --------------------------------------------------------- */
static void reply(const u8 *data, int len)
{
    u8 pkt[65];
    memset(pkt, 0, sizeof(pkt));
    pkt[0] = 0x03;
    memcpy(pkt + 1, data, len > 64 ? 64 : len);
    mp_usb_send_config(pkt);
}

static void reply_record(int layer, int key)
{
    const struct mp_rec *r = key == MP_BTN_KEY ? &mp_button[layer] : &mp_keys[layer][key - 1];
    u8 d[64];
    memset(d, 0, sizeof(d));
    d[0] = 0xFA;                        /* Antwort beginnt mit FA, ab Byte 2 wie die Belegungs-Nachricht */
    d[1] = key;
    d[2] = layer + 1;
    d[3] = r->kind;
    d[4] = r->sub;
    d[5] = r->count;
    memcpy(d + 6, r->entry, sizeof(r->entry));
    reply(d, sizeof(d));
}

void mp_report_key(u8 key, u8 pressed)
{
    if (report_ticks) {
        u8 d[4] = {0xF7, key, pressed, mp_layer + 1};
        reply(d, sizeof(d));
    }
}

void mp_report_layer(void)
{
    u8 d[7] = {0xF6, mp_layer + 1, MP_LAYERS, mp_layer_mask & 0xFF, MP_BUILD, mp_layer_mask >> 8, MP_RELEASE};
    reply(d, sizeof(d));
}

/* ---- Empfang (Interrupt) ----------------------------------------------- */
static void enqueue(const u8 *r)
{
    u8 next = (q_head + 1) % Q_LEN;
    if (next == q_tail) {
        return;                         /* voll: Anfrage verwerfen */
    }
    memcpy(q_buf[q_head], r + 1, 6);   /* Befehlsbyte + 5 Parameter */
    q_head = next;
}

static void bind(const u8 *r)
{
    u8 key = r[2], layer = r[3], kind = r[4];
    if (key < 1 || key > MP_BTN_KEY || layer < 1 || layer > MP_LAYERS) {
        return;
    }
    struct mp_rec *rec = key == MP_BTN_KEY ? &mp_button[layer - 1] : &mp_keys[layer - 1][key - 1];
    if (key == MP_BTN_KEY) {
        button_dirty = 1;
    }
    if (kind == 0) {
        rec->kind = 0;                  /* "aus": nur die Art aendern */
    } else if (kind == 8) {
        return;                         /* Art 8 wird nicht gespeichert */
    } else {
        rec->key = key;
        rec->kind = kind;
        rec->sub = r[5];
        rec->count = r[6] > MP_MAX_ENTRIES ? MP_MAX_ENTRIES : r[6];
        memcpy(rec->entry, r + 7, sizeof(rec->entry));
    }
    dirty_layers |= BIT(layer - 1);
}

void mp_config_rx(const u8 *r)
{
    if (r[0] != 0x03) {
        return;
    }
    switch (r[1]) {
    case 0xF7:                          /* 03 F7 01 sekunden: so lange Tastendruecke melden (0 = aus) */
        if (r[2] == 1) {
            report_ticks = r[3] * 100;
        }
        break;
    case 0xF9:                          /* Farben vom PC: nur RAM, sofort, ohne Antwort */
        mp_led_live(r[2], r[3], r[4], r[5], r[6], r[7]);
        break;
    case 0xFD:
        if (r[2] == 0xFE && r[3] == 0xFF) {
            commit_pending = 1;
        } else {
            bind(r);
        }
        break;
    case 0xFE:
        if (r[2] == 0xB1) {             /* Vorschau: 03 FE B1 sekunden modus 16 x RGB - nichts wird gespeichert */
            memcpy(preview_msg, r + 3, sizeof(preview_msg));
            preview_pending = 1;
        } else if (r[2] == 0xB0 && r[3] < MP_LAYERS) {
            mp_led_preview(0, 0, NULL);     /* eine laufende Vorschau darf nichts ueberschreiben */
            mp_light_mode[r[3]] = r[4] <= MP_LIGHT_LAST ? r[4] : MP_LIGHT_STATIC;
            memcpy(mp_colors[r[3]], r + 5, sizeof(mp_colors[0]));
            light_show_layer = r[3];    /* sofort anzeigen */
            light_save_delay = 100;     /* nach 1 s ohne weitere Aenderung speichern */
        }
        break;
    case 0xF4:
        if (r[2] == 1) {
            mp_extra_stage(r);
        } else {
            enqueue(r);
        }
        break;
    case 0xF5:
    case 0xFB:
    case 0xFA:
    case 0xEF:
    case 0xED:
    case 0xF6:
    case 0xF8:
    case 0xFC:
        enqueue(r);
        break;
    default:
        break;
    }
}

/* ---- alle 10 ms (Task) ------------------------------------------------- */
/* 03 F5 -> 03 F5 02, dann je 4 Bytes (niedrigstes zuerst): RAM gesamt, Heap gesamt, freie Speicherseiten,
 * Programmgroesse im Flash, Systemtakt in Hz, Laufzeit in Sekunden, freie Seiten waehrend 1 KiB belegt ist
 * (daraus ermittelt der PC die Seitengroesse; 0 = nicht gemessen), fehlgeschlagene Flash-Schreibvorgaenge seit dem
 * Start, Eintragsnummer des letzten davon. xPortGetFreeHeapSize() taugt nicht:
 * es zaehlt den groesseren virtuellen Bereich. */
static void report_system(void)
{
    extern u8 text_begin[], text_end[], HEAP_BEGIN[], HEAP_END[], RAM0_BEG[], RAM0_END[];
    extern u32 pmalloc_get_unused_pages(void);
    extern int clk_get(const char *name);
    u32 pages = pmalloc_get_unused_pages(), probe_pages = 0;
    if (pages >= 32) {                  /* nie die letzte Reserve anfassen */
        u8 *probe = malloc(1024);
        if (probe) {
            memset(probe, 0, 1024);     /* erst der Zugriff belegt sicher echte Seiten */
            probe_pages = pmalloc_get_unused_pages();
            free(probe);
        }
    }
    u32 v[9] = {
        (u32)RAM0_END - (u32)RAM0_BEG,
        (u32)HEAP_END - (u32)HEAP_BEGIN,
        pages,
        (u32)text_end - (u32)text_begin,
        (u32)clk_get("sys"),
        uptime_ticks / 100,
        probe_pages,
        save_errors,
        save_error_id,
    };
    u8 d[2 + sizeof(v)] = {0xF5, 2};
    for (int i = 0; i < sizeof(v); i++) {
        d[2 + i] = v[i / 4] >> (8 * (i % 4));
    }
    reply(d, sizeof(d));
}

/* Vorschau fuer noch nicht gespeicherte Einstellungen: nur im RAM, mit Kopie der echten Werte */
static u8 keep_settings[MP_SET_COUNT];
static u8 keep_fx[MP_LIGHT_COUNT * MP_FX_COUNT];
static u16 try_ticks;                   /* > 0: Vorschauwerte aktiv, danach zurueck */

static void try_end(void)
{
    if (try_ticks) {
        try_ticks = 0;
        memcpy(mp_settings, keep_settings, sizeof(keep_settings));
        memcpy(mp_fx, keep_fx, sizeof(keep_fx));
        mp_led_refresh();
    }
}

static u8 try_set(u8 nr, u8 value)
{
    u8 *target = NULL;
    if (nr < MP_SET_COUNT) {
        target = &mp_settings[nr];
    } else if (nr >= MP_SET_FX_BASE && (unsigned)(nr - MP_SET_FX_BASE) < sizeof(keep_fx)) {
        target = (u8 *)mp_fx + (nr - MP_SET_FX_BASE);
    }
    if (!target) {
        return 0;
    }
    if (!try_ticks) {
        memcpy(keep_settings, mp_settings, sizeof(keep_settings));
        memcpy(keep_fx, mp_fx, sizeof(keep_fx));
    }
    try_ticks = 3000;                   /* 30 s, falls der PC nicht selbst beendet */
    *target = value;
    mp_led_refresh();
    return 1;
}

void mp_config_tick(void)
{
    if (layer_migrate) {                /* alte Ebenen-Fassung: eine Ebene je Takt kompakt neu speichern */
        for (int l = 0; l < MP_LAYERS; l++) {
            if (layer_migrate & BIT(l)) {
                layer_migrate &= ~BIT(l);
                layer_save(l);
                break;
            }
        }
    }
    if (try_ticks && try_ticks == 1) {
        try_end();
    } else if (try_ticks) {
        try_ticks--;
    }
    uptime_ticks++;
    if (report_ticks) {
        report_ticks--;
    }
    while (q_tail != q_head) {
        const u8 *c = q_buf[q_tail];    /* c[0] = Befehlsbyte (Byte 1 der Nachricht) */
        if (c[0] == 0xFB && c[1] == 0xFB && c[2] == 0xFB) {
            u8 d[4] = {0xFB, MP_INFO_KEYS, MP_INFO_KNOBS, MP_INFO_FW};
            reply(d, sizeof(d));
        } else if (c[0] == 0xF4 && c[1] == 2) {
            u8 d[5] = {0xF4, 2, mp_extra_commit(), MP_POOL_SIZE & 0xFF, MP_POOL_SIZE >> 8};
            reply(d, sizeof(d));
        } else if (c[0] == 0xF4 && c[1] == 0) {
            u8 d[64] = {0xF4, 0, c[2], c[3]};
            d[4] = mp_extra_read((c[2] << 8) | c[3], d + 5, 58);
            reply(d, sizeof(d));
        } else if (c[0] == 0xF5) {
            report_system();
        } else if (c[0] == 0xFA && c[1] == 0xB0 && c[2] < MP_LAYERS) {
            u8 d[2 + sizeof(mp_colors[0])];
            d[0] = 0xFA;
            d[1] = mp_light_mode[c[2]];
            memcpy(d + 2, mp_colors[c[2]], sizeof(mp_colors[0]));
            reply(d, sizeof(d));
        } else if (c[0] == 0xFA && c[3] >= 1 && c[3] <= MP_LAYERS) {
            int n = c[1] > MP_BTN_KEY ? MP_BTN_KEY : c[1];     /* 26 = mit Ebenentaste */
            for (int k = 1; k <= n; k++) {
                reply_record(c[3] - 1, k);
            }
        } else if (c[0] == 0xEF && c[1] == 0xEF) {
            go_mask_usb_updata();       /* kehrt nicht zurueck */
        } else if (c[0] == 0xED && c[1] == 0xED) {
            factory_reset();
        } else if (c[0] == 0xFC && c[1] == 0xFC) {
            mp_cfg_write(MP_CFG_DEVTYPE, (void *)(c + 2), 3);   /* Geraetetyp nur speichern */
        } else if (c[0] == 0xF6) {
            /* Erweiterung: 03 F6 0 = abfragen, 03 F6 n (1..9) = Ebene n aktivieren,
             * 03 F6 FE maske_lo maske_hi = Ebenen ein-/ausschalten (Bit n = Ebene n+1, mindestens eine) */
            u16 m = (c[2] | (c[3] << 8)) & ((1 << MP_LAYERS) - 1);
            if (c[1] == 0xFE && m) {
                mp_layer_mask = m;
                save_mask();
                if (!(mp_layer_mask & BIT(mp_layer))) {
                    for (mp_layer = 0; !(mp_layer_mask & BIT(mp_layer)); mp_layer++);
                    mp_led_show_layer(mp_layer);
                }
                mp_report_layer();
            } else if (c[1] >= 1 && c[1] <= MP_LAYERS) {
                mp_set_layer(c[1] - 1);
            } else {
                mp_report_layer();
            }
        } else if (c[0] == 0xF8 && (c[1] == 3 || c[1] == 4)) {
            /* 03 F8 03 nr wert = nur ausprobieren (RAM), 03 F8 04 = zurueck zu den gespeicherten Werten */
            u8 ok = 1;
            if (c[1] == 3) {
                ok = try_set(c[2], c[3]);
            } else {
                try_end();
            }
            u8 d[4] = {0xF8, c[2], c[3], ok};
            reply(d, sizeof(d));
        } else if (c[0] == 0xF8 && c[2] >= MP_SET_FX_BASE && c[1] != 2) {
            /* Einstellungen je Effekt: Nummer 64 + Effekt * 8 + Feld */
            unsigned nr = c[2] - MP_SET_FX_BASE;
            u8 *p = (u8 *)mp_fx, ok = nr < sizeof(mp_fx);
            if (c[1] == 1) {
                try_end();
            }
            if (ok && c[1] == 1 && p[nr] != c[3]) {
                p[nr] = c[3];
                u8 check;
                ok = mp_cfg_write(MP_CFG_EFFECTS, mp_fx, sizeof(mp_fx)) == sizeof(mp_fx)
                     && syscfg_read(MP_CFG_EFFECTS, mp_fx, sizeof(mp_fx)) == sizeof(mp_fx)
                     && (check = p[nr]) == c[3];
                mp_led_refresh();
            }
            u8 d[4] = {0xF8, c[2], nr < sizeof(mp_fx) ? p[nr] : 0, ok};
            reply(d, sizeof(d));
        } else if (c[0] == 0xF8) {
            /* Einstellungen: 03 F8 00 nr = lesen, 03 F8 01 nr wert = speichern, 03 F8 02 = Animation abspielen
             * -> 03 F8 nr wert gueltig */
            u8 op = c[1], nr = c[2], ok = nr < MP_SET_COUNT;
            if (op == 1) {
                try_end();              /* Gespeichert wird immer auf Grundlage der echten Werte */
            }
            if (op == 2) {
                mp_led_start_anim();
            } else if (op == 1 && nr < MP_SET_COUNT && mp_settings[nr] != c[3]) {
                mp_settings[nr] = c[3];
                ok = save_settings();
                if (nr == MP_SET_BOOT_ANIM && c[3]) {
                    mp_led_start_anim();    /* gerade eingeschaltet: einmal zeigen */
                }
            }
            u8 d[4] = {0xF8, nr, nr < MP_SET_COUNT ? mp_settings[nr] : 0, ok};
            reply(d, sizeof(d));
        }
        q_tail = (q_tail + 1) % Q_LEN;
    }

    if (commit_pending) {
        commit_pending = 0;
        u16 d = dirty_layers;
        dirty_layers = 0;
        if (button_dirty) {
            button_dirty = 0;
            save_buttons();
        }
        for (int l = 0; l < MP_LAYERS; l++) {
            if (d & BIT(l)) {
                layer_save(l);
            }
        }
    }

    if (preview_pending) {
        preview_pending = 0;
        mp_led_preview(preview_msg[0], preview_msg[1], preview_msg + 2);
    }

    if (light_show_layer >= 0) {
        mp_led_show_layer(light_show_layer);
        light_show_layer = -1;
    }
    if (light_save_delay && --light_save_delay == 0) {
        save_light();
    }
}

#endif
