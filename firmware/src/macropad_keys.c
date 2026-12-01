/*
 * Makropad: Tastenmatrix, Drehknoepfe, Ebenentaste und Ausfuehren der Belegung.
 *
 * Pinbelegung dieses Geraets:
 *   Matrix-Zeilen (nacheinander auf Low): PB2, PA2, PA1, PA0, PB7, PB6
 *   Matrix-Spalten (Eingang, gedrueckt = Low): PA3, PA4, PB9, PB8
 *   Drehknoepfe: 1 = PB1/PA7, 2 = DP1/DM1, 3 = PB0/PB3
 *   Ebenentaste: PB4 (gedrueckt = High); PB5 als Ausgang High
 */
#include "system/includes.h"
#include "app_config.h"
#include "asm/gpio.h"
#include "asm/power_interface.h"
#include "macropad.h"

#if CONFIG_APP_MACROPAD

static const u8 rows[] = {IO_PORTB_02, IO_PORTA_02, IO_PORTA_01, IO_PORTA_00, IO_PORTB_07, IO_PORTB_06};
/* Spalten von links nach rechts */
static const u8 cols[] = {IO_PORTB_08, IO_PORTB_09, IO_PORTA_03, IO_PORTA_04};
#define ROWS sizeof(rows)
#define COLS sizeof(cols)

/* Tasten-ID je Matrixposition, 0 = unbelegt. Zeile 0: Knopfdruecke (Zuordnung Pin -> ID unveraendert) */
static const u8 keymap[ROWS][COLS] = {
    {18, 21, 24,  0},   /* Knopfdruck oben, Mitte, unten */
    { 1,  2,  3, 4},
    { 5,  6,  7, 8},
    { 9, 10, 11, 12},
    {13, 14, 15, 16},
    { 0,  0,  0, 0},
};

static const u8 knob_pins[3][2] = {
    {IO_PORTB_01, IO_PORTA_07},
    {IO_PORT_DP1, IO_PORT_DM1},
    {IO_PORTB_00, IO_PORTB_03},
};
#define LAYER_PIN IO_PORTB_04
#define ROW7_PIN IO_PORTB_05

static u8 last_scan[ROWS], stable[ROWS];
static u8 knob_state[3];
static s8 knob_acc[3];
static u8 knob_release[3];              /* Taste "losgelassen" im naechsten Tick senden */
static u8 layer_cnt, layer_down;
static struct mp_rec held[MP_BTN_KEY];  /* laufende Belegung: gilt auch fuers Loslassen (Ebene kann wechseln) */
static u8 hold_key, hold_back;          /* "Ebene beim Halten": welche Taste, wohin zurueck */
static u8 knob_read(int k);             /* Drehgeber, weiter unten (RAM-Code) */
static void knobs_poll(void *priv);

/* ---- HID-Zustand ------------------------------------------------------- */
static u8 kb_report[8];                 /* Modifier, 0, 6 Tasten */

static int is_mod(u8 v)
{
    return v >= 0xF1 && v <= 0xF8;
}

static void kb_send(u8 mods, u8 key)
{
    memset(kb_report, 0, sizeof(kb_report));
    kb_report[0] = mods;
    kb_report[2] = key;
    mp_usb_send_keyboard(kb_report);
}

/* Folge mit Pausen: wird im 10-ms-Takt abgespielt. Lange Makros: nach den Eintraegen der Taste
 * folgen die eines Zusatzeintrags (more). */
static struct {
    const struct mp_rec *rec;
    const u8 *more;                     /* Zusatzeintrag oder NULL */
    u8 idx;
    u8 mods;
    u8 key_down;
    u16 wait;                           /* Ticks bis zum naechsten Eintrag */
} seq;

static int seq_count(void)
{
    return seq.rec->count + (seq.more ? seq.more[6] : 0);
}

static const u8 *seq_entry(int i)
{
    return i < seq.rec->count ? seq.rec->entry[i] : seq.more + 7 + 3 * (i - seq.rec->count);
}

static u16 pause_ticks(int i)
{
    const u8 *e = seq_entry(i);
    u16 ms = (e[0] << 8) | e[1];
    return (ms + 9) / 10;
}

static void seq_start(const struct mp_rec *r, const u8 *more)
{
    seq.rec = r;
    seq.more = more;
    seq.idx = 0;
    seq.mods = 0;
    seq.key_down = 0;
    seq.wait = pause_ticks(0);
}

static void seq_tick(void)
{
    if (!seq.rec) {
        return;
    }
    if (seq.key_down) {                 /* vorige Taste loslassen */
        kb_send(0, 0);
        seq.key_down = 0;
        seq.mods = 0;
        if (seq.idx >= seq_count()) {
            seq.rec = NULL;             /* Folge fertig */
        }
        return;
    }
    if (seq.idx >= seq_count()) {
        seq.rec = NULL;
        return;
    }
    if (seq.wait) {
        seq.wait--;
        return;
    }
    u8 v = seq_entry(seq.idx)[2];
    if (is_mod(v)) {
        seq.mods |= BIT(v - 0xF1);      /* gilt fuer die naechste Taste */
    } else if (v) {
        kb_send(seq.mods, v);
        seq.key_down = 1;
    }
    seq.idx++;
    if (seq.idx >= seq_count()) {
        if (!seq.key_down && seq.mods) {
            kb_send(seq.mods, 0);       /* endet mit Modifier: kurz druecken */
            seq.key_down = 1;
        }
        return;
    }
    seq.wait = pause_ticks(seq.idx);
}

/* Kombination: alle Eintraege ausser dem letzten sind Modifier, und keine Pausen */
static int is_chord(const struct mp_rec *r)
{
    for (int i = 0; i < r->count; i++) {
        if (r->entry[i][0] || r->entry[i][1]) {
            return 0;
        }
        if (i < r->count - 1 && !is_mod(r->entry[i][2])) {
            return 0;
        }
    }
    return 1;
}

/* naechste (step 1) oder vorige (step -1) eingeschaltete Ebene */
static void layer_step(int step)
{
    for (int i = 1; i <= MP_LAYERS; i++) {
        u8 next = (mp_layer + MP_LAYERS + step * i) % MP_LAYERS;
        if (mp_layer_mask & BIT(next)) {
            mp_set_layer(next);
            break;
        }
    }
}

static void layer_function(u8 key, const struct mp_rec *r, int pressed)
{
    int target = r->entry[0][2] - 1;
    if (!pressed) {
        if (r->sub == MP_LAYER_HOLD && hold_key == key) {
            hold_key = 0;
            mp_set_layer(hold_back);
        }
        return;
    }
    switch (r->sub) {
    case MP_LAYER_NEXT:
        layer_step(1);
        break;
    case MP_LAYER_PREV:
        layer_step(-1);
        break;
    case MP_LAYER_GOTO:
    case MP_LAYER_HOLD:
        if (target < 0 || target >= MP_LAYERS || !(mp_layer_mask & BIT(target))) {
            break;                      /* Ziel gibt es nicht oder ist ausgeschaltet */
        }
        if (r->sub == MP_LAYER_HOLD && !hold_key) {
            hold_key = key;
            hold_back = mp_layer;
        }
        mp_set_layer(target);
        break;
    }
}

/* Eine Belegung ausfuehren (pressed) bzw. beenden */
static void perform(u8 key, const struct mp_rec *r, const u8 *more, int pressed)
{
    u8 mouse[4];

    switch (r->kind) {
    case MP_KIND_LAYER:
        layer_function(key, r, pressed);
        break;
    case 1:
    case 5:                             /* Tastatur */
        if (!r->count) {
            break;
        }
        if (!more && is_chord(r)) {
            if (pressed) {
                u8 mods = 0, k = 0;
                for (int i = 0; i < r->count; i++) {
                    u8 v = r->entry[i][2];
                    if (is_mod(v)) {
                        mods |= BIT(v - 0xF1);
                    } else {
                        k = v;
                    }
                }
                kb_send(mods, k);
            } else {
                kb_send(0, 0);
            }
        } else if (pressed) {
            seq_start(r, more);
        }
        break;
    case 2:                             /* Medien: Eintrag 0 = Low-, Eintrag 1 = High-Byte */
        mp_usb_send_media(pressed ? (r->entry[0][2] | (r->entry[1][2] << 8)) : 0);
        break;
    case 3:
        if (r->sub == 4) {
            break;                      /* Wischgesten: bei USB nicht umgesetzt */
        }
        /* Maus: Eintrag 0 Modifier, 1 Tasten, 2 dx, 3 dy, 4 Rad */
        if (pressed) {
            if (is_mod(r->entry[0][2])) {
                kb_send(BIT(r->entry[0][2] - 0xF1), 0);
            }
            for (int i = 0; i < 4; i++) {
                mouse[i] = r->entry[i + 1][2];
            }
        } else {
            memset(mouse, 0, sizeof(mouse));
            if (is_mod(r->entry[0][2])) {
                kb_send(0, 0);
            }
        }
        mp_usb_send_mouse(mouse);
        break;
    default:
        break;
    }
}

/* ---- laufende Belegungen: Wiederholen und Ein/Aus ---------------------- */
static struct run {
    u8 on;                              /* Belegung ist gedrueckt (oder eingerastet) */
    u8 flags;                           /* MP_OPT_* */
    u8 latched;                         /* Ein/Aus: eingerastet */
    u8 every, wait;                     /* Wiederholen: Abstand und Rest in Takten */
    u8 phase;                           /* Wiederholen: 1 = gerade kurz losgelassen */
    const u8 *more;
} run[MP_BTN_KEY];

/* Fuer die Beleuchtung: ist die Belegung dieser Taste eingerastet (Ein/Aus, erster Druck gilt noch)? */
u8 mp_key_latched(u8 key)
{
    return key >= 1 && key <= MP_BTN_KEY && run[key - 1].on && run[key - 1].latched;
}

static void run_end(u8 key)
{
    struct run *a = &run[key - 1];
    if (a->on) {
        if (!a->phase) {
            perform(key, &held[key - 1], a->more, 0);
        }
        a->on = a->latched = a->phase = 0;
    }
}

/* Belegung `r` fuer die Taste beginnen; sie wird in held[] kopiert */
static void begin(u8 key, u8 layer, const struct mp_rec *r, const u8 *more, int with_options)
{
    struct run *a = &run[key - 1];
    const u8 *o = with_options ? mp_extra_find(layer, key, MP_X_OPTIONS, -1) : NULL;
    if (a->latched) {                   /* Ein/Aus: zweiter Druck beendet */
        run_end(key);
        return;
    }
    run_end(key);
    if (r != &held[key - 1]) {
        held[key - 1] = *r;
    }
    a->more = more;
    a->flags = o ? o[5] : 0;
    a->every = o && o[3] ? o[3] : 10;
    a->wait = a->every;
    a->on = 1;
    a->latched = (a->flags & MP_OPT_TOGGLE) != 0;
    a->phase = 0;
    perform(key, &held[key - 1], more, 1);
}

static void finish(u8 key)
{
    if (!run[key - 1].latched) {
        run_end(key);
    }
}

static void repeat_tick(void)
{
    for (u8 key = 1; key <= MP_BTN_KEY; key++) {
        struct run *a = &run[key - 1];
        if (!a->on || !(a->flags & MP_OPT_REPEAT) || held[key - 1].kind == MP_KIND_LAYER) {
            continue;
        }
        if (seq.rec == &held[key - 1]) {
            continue;                   /* Folge laeuft noch */
        }
        if (a->wait) {
            a->wait--;
            continue;
        }
        perform(key, &held[key - 1], a->more, a->phase);    /* abwechselnd loslassen und druecken */
        a->phase = !a->phase;
        a->wait = a->phase ? 1 : a->every;
    }
}

/* Zusatzeintrag als Datensatz (fuer perform) */
static void extra_rec(struct mp_rec *r, const u8 *x)
{
    memset(r, 0, sizeof(*r));
    r->key = x[1];
    r->kind = x[4];
    r->sub = x[5];
    r->count = x[6] > MP_MAX_ENTRIES ? MP_MAX_ENTRIES : x[6];
    memcpy(r->entry, x + 7, 3 * r->count);
}

static void begin_extra(u8 key, u8 layer, const u8 *x)
{
    struct mp_rec r;
    extra_rec(&r, x);
    begin(key, layer, &r, NULL, 0);
}

static const struct mp_rec *base_rec(u8 key, u8 layer)
{
    return key == MP_BTN_KEY ? &mp_button[layer] : &mp_keys[layer][key - 1];
}

static void begin_base(u8 key, u8 layer)
{
    begin(key, layer, base_rec(key, layer), mp_extra_find(layer, key, MP_X_MORE, -1), 1);
}

/* ---- Gesten ------------------------------------------------------------ */
enum {
    G_IDLE,
    G_ACTIVE,       /* eine Belegung laeuft, endet beim Loslassen */
    G_WAIT,         /* gedrueckt, noch offen: kurz, halten, Kombination oder Drehen */
    G_AGAIN,        /* kurz losgelassen, wartet auf den zweiten Druck */
    G_COMBO,        /* Teil einer ausgeloesten Kombination */
    G_SPENT,        /* schon verbraucht (gedreht, Kombination beendet) */
};
#define COMBO_TICKS 5                   /* so lange wartet eine Taste auf den Partner */

static struct gesture {
    u8 state;
    u8 layer;                           /* Ebene beim Druecken */
    u8 combo_key;                       /* Taste, unter der die Kombination laeuft */
    u16 ticks;
} gest[MP_BTN_KEY];
static u8 tap_release[MP_BTN_KEY];      /* > 0: kurzer Druck, in so vielen Takten loslassen */

static void tap(u8 key, u8 layer)
{
    begin_base(key, layer);
    if (!run[key - 1].latched) {
        tap_release[key - 1] = 2;
    }
}

/* Knopfdruck-Taste 18, 21, 24: hat der Knopf eine Belegung fuer Drehen bei gedruecktem Knopf? */
static int has_turned(u8 key, u8 layer)
{
    if (key < 18 || key > 24 || (key - 18) % 3) {
        return 0;
    }
    return mp_extra_find(layer, key - 1, MP_X_TURNED, -1) || mp_extra_find(layer, key + 1, MP_X_TURNED, -1);
}

static void gesture_press(u8 key, u8 layer)
{
    struct gesture *g = &gest[key - 1];
    if (tap_release[key - 1]) {
        tap_release[key - 1] = 0;
        finish(key);
    }
    if (g->state == G_AGAIN) {          /* zweiter Druck rechtzeitig */
        const u8 *x = mp_extra_find(g->layer, key, MP_X_DOUBLE, -1);
        if (x) {
            begin_extra(key, g->layer, x);
            g->state = G_ACTIVE;
            return;
        }
    }
    g->layer = layer;
    g->ticks = 0;
    /* wartet der Partner einer Kombination schon? */
    for (u8 other = 1; other <= MP_BTN_KEY; other++) {
        struct gesture *o = &gest[other - 1];
        if (other != key && o->state == G_WAIT && o->layer == layer && o->ticks <= COMBO_TICKS) {
            const u8 *x = mp_extra_combo(layer, key, other);
            if (x) {
                begin_extra(other, layer, x);
                o->state = g->state = G_COMBO;
                o->combo_key = g->combo_key = other;
                return;
            }
        }
    }
    if (mp_extra_combo(layer, key, -1) || mp_extra_find(layer, key, MP_X_HOLD, -1)
        || mp_extra_find(layer, key, MP_X_DOUBLE, -1) || has_turned(key, layer)) {
        g->state = G_WAIT;
    } else {
        begin_base(key, layer);         /* ohne Zusatzfunktion: sofort wie bisher */
        g->state = G_ACTIVE;
    }
}

static void gesture_release(u8 key)
{
    struct gesture *g = &gest[key - 1];
    switch (g->state) {
    case G_ACTIVE:
        finish(key);
        g->state = G_IDLE;
        break;
    case G_WAIT:
        if (mp_extra_find(g->layer, key, MP_X_DOUBLE, -1)) {
            g->state = G_AGAIN;
            g->ticks = 0;
        } else {
            tap(key, g->layer);
            g->state = G_IDLE;
        }
        break;
    case G_COMBO: {
        u8 owner = g->combo_key;
        finish(owner);                  /* die erste losgelassene Taste beendet die Kombination */
        for (u8 other = 1; other <= MP_BTN_KEY; other++) {
            if (gest[other - 1].state == G_COMBO && gest[other - 1].combo_key == owner) {
                gest[other - 1].state = G_SPENT;
            }
        }
        g->state = G_IDLE;
        break;
    }
    case G_AGAIN:
        break;
    default:
        g->state = G_IDLE;
        break;
    }
}

static void gesture_tick(void)
{
    for (u8 key = 1; key <= MP_BTN_KEY; key++) {
        struct gesture *g = &gest[key - 1];
        if (tap_release[key - 1] && !--tap_release[key - 1]) {
            finish(key);
        }
        if (g->state == G_AGAIN) {
            if (++g->ticks >= mp_extra_double_ticks()) {
                tap(key, g->layer);     /* kein zweiter Druck: normaler kurzer Druck */
                g->state = G_IDLE;
            }
            continue;
        }
        if (g->state != G_WAIT) {
            continue;
        }
        if (g->ticks < 0xFFFF) {
            g->ticks++;
        }
        const u8 *x = mp_extra_find(g->layer, key, MP_X_HOLD, -1);
        if (x) {
            if (g->ticks >= mp_extra_hold_ticks()) {
                begin_extra(key, g->layer, x);
                g->state = G_ACTIVE;
            }
        } else if (has_turned(key, g->layer)) {
            continue;                   /* entscheidet sich beim Drehen oder Loslassen */
        } else if (mp_extra_find(g->layer, key, MP_X_DOUBLE, -1)) {
            if (g->ticks >= mp_extra_double_ticks()) {
                begin_base(key, g->layer);      /* lange gedrueckt ohne Haltefunktion: normal halten */
                g->state = G_ACTIVE;
            }
        } else if (g->ticks > COMBO_TICKS) {
            begin_base(key, g->layer);
            g->state = G_ACTIVE;
        }
    }
}

/*
 * Reihenfolge beim schnellen Tippen: Wird eine weitere Taste gedrueckt, waehrend eine andere noch offen ist
 * (kurz, halten oder Doppelklick?), wird die offene zuerst entschieden und ausgegeben. Dafuer laufen alle
 * Tastenereignisse durch eine Warteschlange: das neue Ereignis wartet, bis die Ausgabe davor raus ist.
 */
#define EV_LEN 32
static struct {
    u8 key, pressed;
} events[EV_LEN];
static u8 ev_head, ev_tail;
static u8 ev_wait;                      /* > 0: so viele Takte nichts aus der Warteschlange nehmen */

/* Haltefunktion, die fuer andere Tasten gedacht ist: Ebene oder nur Modifier (Strg, Umschalt ...) */
static int modifies(const u8 *x)
{
    if (x[4] == MP_KIND_LAYER) {
        return 1;
    }
    if (x[4] != 1 || !x[6]) {
        return 0;
    }
    for (int i = 0; i < x[6]; i++) {
        if (!is_mod(x[7 + 3 * i + 2])) {
            return 0;
        }
    }
    return 1;
}

/* Vor dem Druck von `key`: offene andere Tasten entscheiden. 1 = es wurde etwas ausgegeben, `key` muss warten */
static int settle_others(u8 key)
{
    int busy = 0;
    for (u8 other = 1; other <= MP_BTN_KEY; other++) {
        struct gesture *o = &gest[other - 1];
        if (other == key) {
            continue;
        }
        if (tap_release[other - 1]) {
            busy = 1;                   /* ein kurzer Druck ist noch nicht losgelassen */
        } else if (o->state == G_AGAIN) {
            tap(other, o->layer);       /* kein zweiter Klick mehr moeglich: ersten jetzt ausgeben */
            o->state = G_IDLE;
            busy = 1;
        } else if (o->state == G_WAIT) {
            if (has_turned(other, o->layer)
                || (o->ticks <= COMBO_TICKS && mp_extra_combo(o->layer, key, other))) {
                continue;               /* wartet zu Recht: Drehen bzw. Kombination mit dieser Taste */
            }
            const u8 *x = mp_extra_find(o->layer, other, MP_X_HOLD, -1);
            if (x && modifies(x)) {
                begin_extra(other, o->layer, x);    /* Halten fuer Ebene/Modifier gilt sofort */
            } else {
                begin_base(other, o->layer);        /* sonst war es normales Tippen */
            }
            o->state = G_ACTIVE;
            busy = 1;
        }
    }
    return busy;
}

static void events_tick(void)
{
    if (ev_wait) {
        ev_wait--;
        return;
    }
    while (ev_tail != ev_head) {
        u8 key = events[ev_tail].key;
        if (events[ev_tail].pressed) {
            if (settle_others(key)) {
                ev_wait = 1;            /* einen Takt Abstand, dann erneut versuchen */
                return;
            }
            gesture_press(key, mp_layer);
        } else {
            gesture_release(key);
        }
        ev_tail = (ev_tail + 1) % EV_LEN;
    }
}

void mp_keys_release_all(void)
{
    ev_head = ev_tail = ev_wait = 0;
    for (u8 key = 1; key <= MP_BTN_KEY; key++) {
        run_end(key);
        gest[key - 1].state = G_IDLE;
        tap_release[key - 1] = 0;
    }
    if (seq.rec) {
        seq.rec = NULL;
        kb_send(0, 0);
    }
}

static void key_action(u8 key, int pressed)
{
    mp_report_key(key, pressed);                /* vor der Wirkung: die Ebene ist noch die des Drucks */
    mp_led_activity();
    if (pressed && key <= MP_LEDS) {
        mp_led_key_pressed(key);
    }
    u8 next = (ev_head + 1) % EV_LEN;
    if (next == ev_tail) {              /* voll (praktisch nie): alles loslassen statt haengen zu bleiben */
        mp_keys_release_all();
        return;
    }
    events[ev_head].key = key;
    events[ev_head].pressed = pressed;
    ev_head = next;
    if (!ev_wait) {
        events_tick();                  /* ohne Wartezeit sofort */
    }
}

/* Ein Drehschritt (Beginn). Gedrueckter Knopf mit eigener Belegung hat Vorrang. */
static void turn(u8 key, int pressed)
{
    int knob = (key - 17) / 3;
    u8 push = 18 + 3 * knob;
    struct gesture *g = &gest[push - 1];
    if (pressed && (g->state == G_WAIT || g->state == G_SPENT)) {
        const u8 *x = mp_extra_find(g->layer, key, MP_X_TURNED, -1);
        if (x) {
            mp_report_key(key, pressed);
            mp_led_activity();
            g->state = G_SPENT;         /* der Knopfdruck selbst loest nichts mehr aus */
            gest[key - 1].state = G_ACTIVE;     /* damit das Loslassen die Funktion beendet */
            begin_extra(key, g->layer, x);
            return;
        }
    }
    key_action(key, pressed);
}

/* ---- Eingaenge --------------------------------------------------------- */
static void pin_input_pullup(u32 pin)
{
    gpio_set_die(pin, 1);
    gpio_set_direction(pin, 1);
    gpio_set_pull_down(pin, 0);
    gpio_set_pull_up(pin, 1);
}

void mp_keys_init(void)
{
    for (int i = 0; i < ROWS; i++) {
        gpio_set_die(rows[i], 1);
        gpio_set_pull_up(rows[i], 0);
        gpio_set_pull_down(rows[i], 0);
        gpio_direction_output(rows[i], 1);
    }
    for (int i = 0; i < COLS; i++) {
        pin_input_pullup(cols[i]);
    }
    usb1_iomode(1);                     /* DP1/DM1 als GPIO (Knopf 2) */
    for (int k = 0; k < 3; k++) {
        pin_input_pullup(knob_pins[k][0]);
        pin_input_pullup(knob_pins[k][1]);
    }
    for (int k = 0; k < 3; k++) {
        knob_state[k] = knob_read(k);
    }
    /* PB5 (siebte, unbestueckte Matrix-Zeile) fest als Ausgang High statt offen */
    gpio_set_pull_up(ROW7_PIN, 0);
    gpio_set_pull_down(ROW7_PIN, 0);
    gpio_direction_output(ROW7_PIN, 1);
    gpio_set_die(LAYER_PIN, 1);
    gpio_set_direction(LAYER_PIN, 1);
    gpio_set_pull_up(LAYER_PIN, 0);
    gpio_set_pull_down(LAYER_PIN, 1);   /* Eingang mit Pull-down */
    usr_timer_add(NULL, knobs_poll, 2, 1);   /* Drehgeber alle 2 ms */
}

static u8 scan_row(int r)
{
    u8 v = 0;
    gpio_set_output_value(rows[r], 0);
    for (volatile int d = 0; d < 20; d++);      /* Pegel einschwingen lassen */
    for (int c = 0; c < COLS; c++) {
        if (!gpio_read(cols[c])) {
            v |= BIT(c);
        }
    }
    gpio_set_output_value(rows[r], 1);
    return v;
}

static void matrix_tick(void)
{
    for (int r = 0; r < ROWS; r++) {
        u8 v = scan_row(r);
        if (v != last_scan[r]) {        /* Entprellung: zweimal gleich */
            last_scan[r] = v;
            continue;
        }
        u8 changed = v ^ stable[r];
        stable[r] = v;
        for (int c = 0; c < COLS; c++) {
            if ((changed & BIT(c)) && keymap[r][c]) {
                key_action(keymap[r][c], (v & BIT(c)) != 0);
            }
        }
    }
}

/*
 * Drehgeber: Zustand AB, Ruhe = 11 (Pull-up). Ein Schritt zaehlt beim Rueckkehren in die Ruhe.
 * Abfrage alle 2 ms im Interrupt (usr_timer), damit bei schnellem Drehen keine Schritte verloren gehen
 * (mit 10 ms ging am Geraet ein Schritt verloren). Im RAM und nur mit Registerzugriffen, damit es auch
 * waehrend eines Flash-Schreibvorgangs laufen kann. Gesendet wird im 10-ms-Takt (knobs_tick).
 */
static s8 quad[16] = {                  /* nicht const: liegt so im RAM */ 
    0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
static volatile u8 knob_steps[3][2];    /* gezaehlte Schritte: [Knopf][0 = links, 1 = rechts] */

AT_VOLATILE_RAM_CODE
static u8 knob_read(int k)
{
    u32 pa = JL_PORTA->IN, pb = JL_PORTB->IN, u1 = JL_USB1->CON0;
    switch (k) {
    case 0:  return (((pb >> 1) & 1) << 1) | ((pa >> 7) & 1);    /* PB1, PA7 */
    case 1:  return (((u1 >> 17) & 1) << 1) | ((u1 >> 16) & 1); /* DP1, DM1 (wie usb_read) */
    default: return ((pb & 1) << 1) | ((pb >> 3) & 1);           /* PB0, PB3 */
    }
}

AT_VOLATILE_RAM_CODE
static void knobs_poll(void *priv)
{
    for (int k = 0; k < 3; k++) {
        u8 s = knob_read(k);
        if (s == knob_state[k]) {
            continue;
        }
        knob_acc[k] += quad[(knob_state[k] << 2) | s];
        knob_state[k] = s;
        if (s == 3) {
            if (knob_acc[k] >= 2 && knob_steps[k][1] < 255) {
                knob_steps[k][1]++;
            } else if (knob_acc[k] <= -2 && knob_steps[k][0] < 255) {
                knob_steps[k][0]++;
            }
            knob_acc[k] = 0;
        }
    }
}

static u16 knob_quiet[3];                /* Takte seit dem letzten Schritt */
static u8 knob_queue[3][2];             /* noch auszufuehrende Schritte, nach Beschleunigung */

static void knobs_tick(void)
{
    u8 v = mp_settings[MP_SET_KNOBS];
    u8 opt = v >= 100 && v < 132 ? v - 100 : 0;
    static const u8 factor[4] = {1, 2, 3, 5};
    for (int k = 0; k < 3; k++) {
        if (knob_quiet[k] < 1000) {
            knob_quiet[k]++;
        }
        for (int dir = 0; dir < 2; dir++) {
            u8 n = knob_steps[k][dir];
            if (!n) {
                continue;
            }
            knob_steps[k][dir] -= n;
            /* schnell gedreht (Schritte kuerzer als 80 ms nacheinander): vervielfachen */
            unsigned add = n * (knob_quiet[k] < 8 ? factor[opt >> 3] : 1);
            knob_queue[k][dir] = knob_queue[k][dir] + add > 60 ? 60 : knob_queue[k][dir] + add;
            knob_queue[k][!dir] = 0;    /* Richtungswechsel: alten Rest verwerfen */
            knob_quiet[k] = 0;
        }
        if (knob_release[k]) {          /* voriger Schritt: "losgelassen" senden */
            turn(knob_release[k], 0);
            knob_release[k] = 0;
            continue;
        }
        for (int dir = 0; dir < 2; dir++) {
            if (knob_queue[k][dir]) {
                knob_queue[k][dir]--;
                u8 key = dir ? 19 + 3 * k : 17 + 3 * k;   /* links = 17+3k, rechts = 19+3k */
                turn(key, 1);
                knob_release[k] = key;
                break;
            }
        }
    }
}

/* Ebene wechseln (Taste oder USB) und dem Rechner melden */
void mp_set_layer(u8 layer)
{
    if (layer >= MP_LAYERS || !(mp_layer_mask & BIT(layer))) {
        mp_report_layer();              /* ausgeschaltet: bleibt, Stand melden */
        return;
    }
    mp_layer = layer;
    mp_led_show_layer(mp_layer);
    mp_led_activity();
    mp_led_layer_flash();
    mp_report_layer();
}

/*
 * Ebenentaste PB4 (gedrueckt = High). Normal: Eingang mit Pull-down. Ebenen-LEDs "dauerhaft" (experimentell): PB4 liegt als
 * Ausgang auf High und versorgt die LEDs auch ohne Druck; zum Lesen kurz Eingang ohne Pulls und PB5 auf Low - ist die
 * Taste gedrueckt, zieht PB5 den Strang herunter, sonst haelt er seine Ladung.
 */
static u8 layer_powered;

static int layer_pressed(void)
{
    int powered = mp_settings[MP_SET_INDICATOR] == 2;
    if (powered != layer_powered) {
        layer_powered = powered;
        gpio_set_hd(LAYER_PIN, powered);        /* starker Treiber: die LEDs ziehen Strom aus dem Pin */
        gpio_set_hd0(LAYER_PIN, powered);
        if (!powered) {
            gpio_set_direction(LAYER_PIN, 1);
            gpio_set_pull_up(LAYER_PIN, 0);
            gpio_set_pull_down(LAYER_PIN, 1);
        }
    }
    if (!powered) {
        return gpio_read(LAYER_PIN) != 0;
    }
    gpio_set_pull_down(LAYER_PIN, 0);
    gpio_set_direction(LAYER_PIN, 1);
    gpio_set_output_value(ROW7_PIN, 0);
    for (volatile int d = 0; d < 40; d++);
    int pressed = gpio_read(LAYER_PIN) == 0;
    gpio_set_output_value(ROW7_PIN, 1);
    gpio_direction_output(LAYER_PIN, 1);
    return pressed;
}

/* Ebenentaste: eine Taste wie jede andere (ID 26), 2 Takte = 20 ms entprellt */
static void layer_tick(void)
{
    int pressed = layer_pressed();
    if (pressed == layer_down) {
        layer_cnt = 0;
        return;
    }
    if (++layer_cnt < 2) {
        return;
    }
    layer_cnt = 0;
    layer_down = pressed;
    key_action(MP_BTN_KEY, pressed);
}

void mp_keys_tick(void)
{
    matrix_tick();
    knobs_tick();
    layer_tick();
    gesture_tick();
    events_tick();
    repeat_tick();
    seq_tick();
}

#endif
