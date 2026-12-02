/*
 * Macropad: key matrix, rotary knobs, layer button and running the assignments.
 *
 * Pinout of this device:
 *   Matrix rows (driven low one after another): PB2, PA2, PA1, PA0, PB7, PB6
 *   Matrix columns (input, pressed = low): PA3, PA4, PB9, PB8
 *   Rotary knobs: 1 = PB1/PA7, 2 = DP1/DM1, 3 = PB0/PB3
 *   Layer button: PB4 (pressed = high); PB5 as output high
 */
#include "system/includes.h"
#include "app_config.h"
#include "asm/gpio.h"
#include "asm/power_interface.h"
#include "macropad.h"

#if CONFIG_APP_MACROPAD

static const u8 rows[] = {IO_PORTB_02, IO_PORTA_02, IO_PORTA_01, IO_PORTA_00, IO_PORTB_07, IO_PORTB_06};
/* columns from left to right */
static const u8 cols[] = {IO_PORTB_08, IO_PORTB_09, IO_PORTA_03, IO_PORTA_04};
#define ROWS sizeof(rows)
#define COLS sizeof(cols)

/* key ID per matrix position, 0 = unused. Row 0: knob presses (mapping pin -> ID unchanged) */
static const u8 keymap[ROWS][COLS] = {
    {18, 21, 24,  0},   /* knob press top, middle, bottom */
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
static u8 knob_release[3];              /* send "released" for the key in the next tick */
static u8 layer_cnt, layer_down;
static struct mp_rec held[MP_BTN_KEY];  /* running assignment: also applies to the release (the layer may change) */
static u8 hold_key, hold_back;          /* "layer while held": which key, where to go back to */
static u8 knob_read(int k);             /* rotary encoders, further down (RAM code) */
static void knobs_poll(void *priv);

/* ---- HID state --------------------------------------------------------- */
static u8 kb_report[8];                 /* modifier, 0, 6 keys */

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

/* Sequence with pauses: played back on the 10 ms tick. Long macros: the entries of the key are
 * followed by those of an extra entry (more). */
static struct {
    const struct mp_rec *rec;
    const u8 *more;                     /* extra entry or NULL */
    u8 idx;
    u8 mods;
    u8 key_down;
    u16 wait;                           /* ticks until the next entry */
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
    if (seq.key_down) {                 /* release the previous key */
        kb_send(0, 0);
        seq.key_down = 0;
        seq.mods = 0;
        if (seq.idx >= seq_count()) {
            seq.rec = NULL;             /* sequence finished */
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
        seq.mods |= BIT(v - 0xF1);      /* applies to the next key */
    } else if (v) {
        kb_send(seq.mods, v);
        seq.key_down = 1;
    }
    seq.idx++;
    if (seq.idx >= seq_count()) {
        if (!seq.key_down && seq.mods) {
            kb_send(seq.mods, 0);       /* ends with a modifier: press it briefly */
            seq.key_down = 1;
        }
        return;
    }
    seq.wait = pause_ticks(seq.idx);
}

/* combination: all entries except the last are modifiers, and no pauses */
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

/* next (step 1) or previous (step -1) enabled layer */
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
            break;                      /* target does not exist or is switched off */
        }
        if (r->sub == MP_LAYER_HOLD && !hold_key) {
            hold_key = key;
            hold_back = mp_layer;
        }
        mp_set_layer(target);
        break;
    }
}

/* Run an assignment (pressed) or end it */
static void perform(u8 key, const struct mp_rec *r, const u8 *more, int pressed)
{
    u8 mouse[4];

    switch (r->kind) {
    case MP_KIND_LAYER:
        layer_function(key, r, pressed);
        break;
    case 1:
    case 5:                             /* keyboard */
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
    case 2:                             /* media: entry 0 = low byte, entry 1 = high byte */
        mp_usb_send_media(pressed ? (r->entry[0][2] | (r->entry[1][2] << 8)) : 0);
        break;
    case 3:
        if (r->sub == 4) {
            break;                      /* swipe gestures: not implemented for USB */
        }
        /* mouse: entry 0 modifier, 1 buttons, 2 dx, 3 dy, 4 wheel */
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

/* ---- Running assignments: repeat and on/off ----------------------------- */
static struct run {
    u8 on;                              /* assignment is pressed (or latched) */
    u8 flags;                           /* MP_OPT_* */
    u8 latched;                         /* on/off: latched */
    u8 every, wait;                     /* repeat: interval and remainder in ticks */
    u8 phase;                           /* repeat: 1 = just briefly released */
    const u8 *more;
} run[MP_BTN_KEY];

/* For the lighting: is this key's assignment latched (on/off, first press still applies)? */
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

/* Start assignment `r` for the key; it is copied into held[] */
static void begin(u8 key, u8 layer, const struct mp_rec *r, const u8 *more, int with_options)
{
    struct run *a = &run[key - 1];
    const u8 *o = with_options ? mp_extra_find(layer, key, MP_X_OPTIONS, -1) : NULL;
    if (a->latched) {                   /* on/off: second press ends it */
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
            continue;                   /* sequence still running */
        }
        if (a->wait) {
            a->wait--;
            continue;
        }
        perform(key, &held[key - 1], a->more, a->phase);    /* release and press alternately */
        a->phase = !a->phase;
        a->wait = a->phase ? 1 : a->every;
    }
}

/* extra entry as a record (for perform) */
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

/* ---- Gestures ---------------------------------------------------------- */
enum {
    G_IDLE,
    G_ACTIVE,       /* an assignment is running, ends on release */
    G_WAIT,         /* pressed, still open: tap, hold, combination or turn */
    G_AGAIN,        /* briefly released, waiting for the second press */
    G_COMBO,        /* part of a triggered combination */
    G_SPENT,        /* already used up (turned, combination ended) */
};
#define COMBO_TICKS 5                   /* a key waits this long for its partner */

static struct gesture {
    u8 state;
    u8 layer;                           /* layer at the time of the press */
    u8 combo_key;                       /* key under which the combination runs */
    u16 ticks;
} gest[MP_BTN_KEY];
static u8 tap_release[MP_BTN_KEY];      /* > 0: short press, release after this many ticks */

static void tap(u8 key, u8 layer)
{
    begin_base(key, layer);
    if (!run[key - 1].latched) {
        tap_release[key - 1] = 2;
    }
}

/* knob press key 18, 21, 24: does the knob have an assignment for turning while pressed? */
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
    if (g->state == G_AGAIN) {          /* second press in time */
        const u8 *x = mp_extra_find(g->layer, key, MP_X_DOUBLE, -1);
        if (x) {
            begin_extra(key, g->layer, x);
            g->state = G_ACTIVE;
            return;
        }
    }
    g->layer = layer;
    g->ticks = 0;
    /* is the partner of a combination already waiting? */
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
        begin_base(key, layer);         /* without an extra function: immediately, as before */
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
        finish(owner);                  /* the first released key ends the combination */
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
                tap(key, g->layer);     /* no second press: normal short press */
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
            continue;                   /* decided on turning or releasing */
        } else if (mp_extra_find(g->layer, key, MP_X_DOUBLE, -1)) {
            if (g->ticks >= mp_extra_double_ticks()) {
                begin_base(key, g->layer);      /* held long without a hold function: hold normally */
                g->state = G_ACTIVE;
            }
        } else if (g->ticks > COMBO_TICKS) {
            begin_base(key, g->layer);
            g->state = G_ACTIVE;
        }
    }
}

/*
 * Order when typing fast: if another key is pressed while a different one is still open
 * (tap, hold or double click?), the open one is decided and sent first. For this all
 * key events go through a queue: the new event waits until the output before it is out.
 */
#define EV_LEN 32
static struct {
    u8 key, pressed;
} events[EV_LEN];
static u8 ev_head, ev_tail;
static u8 ev_wait;                      /* > 0: take nothing from the queue for this many ticks */

/* hold function meant for other keys: layer or modifiers only (Ctrl, Shift ...) */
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

/* Before the press of `key`: decide other open keys. 1 = something was sent, `key` has to wait */
static int settle_others(u8 key)
{
    int busy = 0;
    for (u8 other = 1; other <= MP_BTN_KEY; other++) {
        struct gesture *o = &gest[other - 1];
        if (other == key) {
            continue;
        }
        if (tap_release[other - 1]) {
            busy = 1;                   /* a short press has not been released yet */
        } else if (o->state == G_AGAIN) {
            tap(other, o->layer);       /* no second click possible any more: send the first one now */
            o->state = G_IDLE;
            busy = 1;
        } else if (o->state == G_WAIT) {
            if (has_turned(other, o->layer)
                || (o->ticks <= COMBO_TICKS && mp_extra_combo(o->layer, key, other))) {
                continue;               /* waits rightly: turning or combination with this key */
            }
            const u8 *x = mp_extra_find(o->layer, other, MP_X_HOLD, -1);
            if (x && modifies(x)) {
                begin_extra(other, o->layer, x);    /* hold for layer/modifier applies at once */
            } else {
                begin_base(other, o->layer);        /* otherwise it was normal typing */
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
                ev_wait = 1;            /* one tick gap, then try again */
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
    mp_report_key(key, pressed);                /* before the effect: the layer is still that of the press */
    mp_led_activity();
    if (pressed && key <= MP_LEDS) {
        mp_led_key_pressed(key);
    }
    u8 next = (ev_head + 1) % EV_LEN;
    if (next == ev_tail) {              /* full (practically never): release everything instead of getting stuck */
        mp_keys_release_all();
        return;
    }
    events[ev_head].key = key;
    events[ev_head].pressed = pressed;
    ev_head = next;
    if (!ev_wait) {
        events_tick();                  /* immediately, without waiting */
    }
}

/* One turn step (start). A pressed knob with its own assignment takes precedence. */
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
            g->state = G_SPENT;         /* the knob press itself no longer triggers anything */
            gest[key - 1].state = G_ACTIVE;     /* so that the release ends the function */
            begin_extra(key, g->layer, x);
            return;
        }
    }
    key_action(key, pressed);
}

/* ---- Inputs ------------------------------------------------------------ */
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
    usb1_iomode(1);                     /* DP1/DM1 as GPIO (knob 2) */
    for (int k = 0; k < 3; k++) {
        pin_input_pullup(knob_pins[k][0]);
        pin_input_pullup(knob_pins[k][1]);
    }
    for (int k = 0; k < 3; k++) {
        knob_state[k] = knob_read(k);
    }
    /* PB5 (seventh, unpopulated matrix row) fixed as output high instead of floating */
    gpio_set_pull_up(ROW7_PIN, 0);
    gpio_set_pull_down(ROW7_PIN, 0);
    gpio_direction_output(ROW7_PIN, 1);
    gpio_set_die(LAYER_PIN, 1);
    gpio_set_direction(LAYER_PIN, 1);
    gpio_set_pull_up(LAYER_PIN, 0);
    gpio_set_pull_down(LAYER_PIN, 1);   /* input with pull-down */
    usr_timer_add(NULL, knobs_poll, 2, 1);   /* rotary encoders every 2 ms */
}

static u8 scan_row(int r)
{
    u8 v = 0;
    gpio_set_output_value(rows[r], 0);
    for (volatile int d = 0; d < 20; d++);      /* let the levels settle */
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
        if (v != last_scan[r]) {        /* debouncing: the same twice */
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
 * Rotary encoder: state AB, rest = 11 (pull-up). A step counts when it returns to rest.
 * Polled every 2 ms in the interrupt (usr_timer), so that no steps are lost when turning fast
 * (with 10 ms the device lost a step). In RAM and with register access only, so that it can also run
 * during a flash write. Sending happens on the 10 ms tick (knobs_tick).
 */
static s8 quad[16] = {                  /* not const: so it lives in RAM */ 
    0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
static volatile u8 knob_steps[3][2];    /* counted steps: [knob][0 = left, 1 = right] */

AT_VOLATILE_RAM_CODE
static u8 knob_read(int k)
{
    u32 pa = JL_PORTA->IN, pb = JL_PORTB->IN, u1 = JL_USB1->CON0;
    switch (k) {
    case 0:  return (((pb >> 1) & 1) << 1) | ((pa >> 7) & 1);    /* PB1, PA7 */
    case 1:  return (((u1 >> 17) & 1) << 1) | ((u1 >> 16) & 1); /* DP1, DM1 (like usb_read) */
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

static u16 knob_quiet[3];                /* ticks since the last step */
static u8 knob_queue[3][2];             /* steps still to run, after acceleration */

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
            /* turned fast (steps less than 80 ms apart): multiply */
            unsigned add = n * (knob_quiet[k] < 8 ? factor[opt >> 3] : 1);
            knob_queue[k][dir] = knob_queue[k][dir] + add > 60 ? 60 : knob_queue[k][dir] + add;
            knob_queue[k][!dir] = 0;    /* change of direction: drop the old remainder */
            knob_quiet[k] = 0;
        }
        if (knob_release[k]) {          /* previous step: send "released" */
            turn(knob_release[k], 0);
            knob_release[k] = 0;
            continue;
        }
        for (int dir = 0; dir < 2; dir++) {
            if (knob_queue[k][dir]) {
                knob_queue[k][dir]--;
                u8 key = dir ? 19 + 3 * k : 17 + 3 * k;   /* left = 17+3k, right = 19+3k */
                turn(key, 1);
                knob_release[k] = key;
                break;
            }
        }
    }
}

/* change the layer (key or USB) and report it to the computer */
void mp_set_layer(u8 layer)
{
    if (layer >= MP_LAYERS || !(mp_layer_mask & BIT(layer))) {
        mp_report_layer();              /* switched off: stays, report the state */
        return;
    }
    mp_layer = layer;
    mp_led_show_layer(mp_layer);
    mp_led_activity();
    mp_led_layer_flash();
    mp_report_layer();
}

/*
 * Layer button PB4 (pressed = high). Normal: input with pull-down. Layer LEDs "always on" (experimental): PB4 is an
 * output driven high and powers the LEDs even without a press; to read it, briefly input without pulls and PB5 low - if
 * the button is pressed, PB5 pulls the line down, otherwise it keeps its charge.
 */
static u8 layer_powered;

static int layer_pressed(void)
{
    int powered = mp_settings[MP_SET_INDICATOR] == 2;
    if (powered != layer_powered) {
        layer_powered = powered;
        gpio_set_hd(LAYER_PIN, powered);        /* strong driver: the LEDs draw current from the pin */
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

/* layer button: a key like any other (ID 26), debounced over 2 ticks = 20 ms */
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
