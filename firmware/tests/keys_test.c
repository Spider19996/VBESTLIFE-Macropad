/*
 * Tests the gesture engine of the firmware on the PC: the real macropad_keys.c and macropad_extra.c, with a
 * simulated key matrix. Output is a log of what would go over USB.   Run: python3 firmware/tests/run.py
 */
#include <stdio.h>
#include <stdlib.h>
#include "macropad_extra.c"
#include "macropad_keys.c"

struct mp_rec mp_keys[MP_LAYERS][MP_KEYS];
struct mp_rec mp_button[MP_LAYERS];
u8 mp_layer;
u16 mp_layer_mask = 7;
u8 mp_settings[MP_SET_COUNT];
struct fake_port fake_porta, fake_portb;
struct fake_usb fake_usb1;

/* ---- simulated hardware ------------------------------------------------ */
static u8 down[27];
static u32 active_row;
static char out[4096];
static void say(const char *fmt, int a, int b)
{
    snprintf(out + strlen(out), sizeof(out) - strlen(out), fmt, a, b);
}
void gpio_set_die(u32 p, u32 v) {}
void gpio_set_direction(u32 p, u32 v) {}
void gpio_set_pull_up(u32 p, u32 v) {}
void gpio_set_pull_down(u32 p, u32 v) {}
int gpio_set_hd(u32 p, int v) { return 0; }
u32 gpio_set_hd0(u32 p, u32 v) { return 0; }
void gpio_direction_output(u32 p, u32 v) {}
void usb1_iomode(int v) {}
void gpio_set_output_value(u32 pin, u32 value)
{
    if (!value) {
        active_row = pin;
    }
}
int gpio_read(u32 pin)
{
    if (pin == LAYER_PIN) {
        return down[MP_BTN_KEY];
    }
    for (unsigned r = 0; r < ROWS; r++) {
        for (unsigned c = 0; c < COLS; c++) {
            if (rows[r] == active_row && cols[c] == pin && keymap[r][c]) {
                return !down[keymap[r][c]];
            }
        }
    }
    return 1;
}
static u8 flash[64][512];
static u16 flash_len[64];
int syscfg_read(u16 id, void *b, u16 n)
{
    if (flash_len[id] != n) {
        return -1;
    }
    memcpy(b, flash[id], n);
    return n;
}
int syscfg_write(u16 id, const void *b, u16 n)
{
    memcpy(flash[id], b, n);
    flash_len[id] = n;
    return n;
}
int mp_cfg_write(u16 id, void *b, u16 n) { return syscfg_write(id, b, n); }
int usr_timer_add(void *p, void (*f)(void *), u32 ms, u8 prio) { return 0; }
int mp_usb_send_keyboard(const u8 *r) { say("k%02x.%02x ", r[0], r[2]); return 1; }
int mp_usb_send_mouse(const u8 *r) { say("m%d.%d ", r[0], r[3]); return 1; }
int mp_usb_send_media(u16 u) { say("c%x%.0d ", u, 0); return 1; }
int mp_usb_send_config(const u8 *r) { return 1; }
void mp_report_key(u8 k, u8 p) {}
void mp_report_layer(void) {}
void mp_led_activity(void) {}
void mp_led_key_pressed(u8 k) {}
void mp_led_show_layer(u8 l) {}
void mp_led_layer_flash(void) {}

/* ---- helpers ----------------------------------------------------------- */
static void ticks(int n)
{
    while (n--) {
        mp_keys_tick();
    }
}
static void press(int key) { down[key] = 1; ticks(2); }
static void release(int key) { down[key] = 0; ticks(2); }

static void key_rec(struct mp_rec *r, u8 key, u8 mods, u8 code)
{
    memset(r, 0, sizeof(*r));
    r->key = key;
    r->kind = 1;
    r->sub = 1;
    if (mods) {
        r->entry[r->count++][2] = mods;
    }
    if (code) {
        r->entry[r->count++][2] = code;
    }
}

static u8 block[MP_POOL_SIZE];
static int used = 8;
static void extra(u8 layer, u8 key, u8 trigger, u8 arg, u8 kind, u8 sub, int n, const u8 *values)
{
    u8 *p = block + used;
    p[0] = layer; p[1] = key; p[2] = trigger; p[3] = arg; p[4] = kind; p[5] = sub; p[6] = n;
    for (int i = 0; i < n; i++) {
        p[7 + 3 * i] = p[8 + 3 * i] = 0;
        p[9 + 3 * i] = values[i];
    }
    used += 7 + 3 * n;
}

static void reset(void)
{
    mp_keys_release_all();
    memset(down, 0, sizeof(down));
    ticks(120);
    memset(block, 0, sizeof(block));
    used = 8;
    mp_layer = 0;
    for (int l = 0; l < MP_LAYERS; l++) {
        for (int k = 1; k <= MP_KEYS; k++) {
            key_rec(&mp_keys[l][k - 1], k, 0, 3 + k + 32 * l);   /* key 1 sends 04, key 2 sends 05, ... */
        }
        memset(&mp_button[l], 0, sizeof(mp_button[l]));
    }
}

static void load(void)
{
    u8 sum = 0;
    for (int i = 8; i < used; i++) {
        sum += block[i];
    }
    u8 head[8] = {0x4D, 1, 40, 25, used & 0xFF, used >> 8, sum, 0};
    memcpy(block, head, 8);
    memcpy(stage, block, sizeof(stage));
    if (!mp_extra_commit()) {
        printf("FAIL: test block rejected\n");
        exit(1);
    }
    out[0] = 0;
}

static int failures;
static void expect(const char *name, const char *want)
{
    if (strcmp(out, want)) {
        printf("FAIL %s\n  expected: %s\n  got:      %s\n", name, want, out);
        failures++;
    } else {
        printf("ok   %s\n", name);
    }
    out[0] = 0;
}

int main(void)
{
    static const u8 x[] = {0x1b}, ctrl[] = {0xF1}, mute[] = {0xE2, 0};
    mp_keys_init();

    reset(); load();
    press(1); release(1); ticks(10);
    expect("plain key reacts at once", "k00.04 k00.00 ");

    /* the reason for the queue: key 1 has a hold function, then key 2 is typed quickly */
    reset(); extra(1, 1, MP_X_HOLD, 0, 1, 1, 1, x); load();
    press(1); press(2); release(1); release(2); ticks(80);
    expect("waiting hold key stays first (still held)", "k00.04 k00.05 k00.00 k00.00 ");

    reset(); extra(1, 1, MP_X_HOLD, 0, 1, 1, 1, x); load();
    press(1); release(1); press(2); release(2); ticks(80);
    expect("tap, then next key right away", "k00.04 k00.00 k00.05 k00.00 ");

    reset(); extra(1, 1, MP_X_DOUBLE, 0, 1, 1, 1, x); load();
    press(1); release(1); press(2); release(2); ticks(80);
    expect("pending double click is sent before the next key", "k00.04 k00.00 k00.05 k00.00 ");

    reset(); extra(1, 1, MP_X_DOUBLE, 0, 1, 1, 1, x); load();
    press(1); release(1); press(1); release(1); ticks(80);
    expect("double click", "k00.1b k00.00 ");

    reset(); extra(1, 1, MP_X_HOLD, 0, 1, 1, 1, x); load();
    press(1); ticks(60); release(1);
    expect("hold", "k00.1b k00.00 ");

    reset(); extra(1, 1, MP_X_HOLD, 0, 1, 1, 1, ctrl); load();
    press(1); press(2); release(2); release(1); ticks(10);
    if (!strstr(out, "k01.00 ") || strstr(out, "k00.04")) {
        expect("a hold function of only modifiers counts at once", "k01.00 ...");
    } else {
        printf("ok   a hold function of only modifiers counts at once\n");
        out[0] = 0;
    }

    reset(); extra(1, 1, MP_X_COMBO, 2, 1, 1, 1, x); load();
    press(1); press(2); release(1); release(2); ticks(20);
    expect("two keys together", "k00.1b k00.00 ");

    reset(); extra(1, 1, MP_X_COMBO, 2, 1, 1, 1, x); load();
    press(1); press(3); release(1); release(3); ticks(20);
    expect("combo key followed by another key keeps the order", "k00.04 k00.06 k00.00 k00.00 ");

    reset(); load();
    reset(); extra(1, 17, MP_X_TURNED, 0, 2, 1, 2, mute); load();
    down[18] = 1; ticks(3);
    knob_steps[0][0] = 1; ticks(5);
    down[18] = 0; ticks(20);
    expect("turning a pressed knob releases again and swallows the press", "ce2 c0 ");

    reset(); extra(1, 1, MP_X_HOLD, 0, 1, 1, 1, x); load();
    for (int i = 0; i < 40; i++) {              /* hammering several keys must not leave anything stuck */
        down[1 + i % 3] ^= 1;
        ticks(2);
    }
    memset(down, 0, sizeof(down));
    ticks(150);
    {
        size_t n = strlen(out);
        int stuck = n < 7 || strcmp(out + n - 7, "k00.00 ");
        for (int k = 0; k < MP_BTN_KEY; k++) {
            stuck |= run[k].on || gest[k].state == G_ACTIVE || gest[k].state == G_WAIT;
        }
        printf(stuck ? "FAIL nothing stays pressed\n" : "ok   nothing stays pressed\n");
        failures += stuck;
    }

    /* for the lighting: a key with on/off is latched after the first press and free after the second */
    {
        reset(); extra(1, 1, MP_X_OPTIONS, 10, 0, MP_OPT_TOGGLE, 0, NULL); load();
        int ok = !mp_key_latched(1);
        press(1); release(1); ticks(5);
        ok &= mp_key_latched(1) == 1;
        ok &= !mp_key_latched(2) && !mp_key_latched(0) && !mp_key_latched(MP_BTN_KEY + 1);   /* others and nonsense */
        press(2); ok &= !mp_key_latched(2); release(2); ticks(5);              /* a plain key is never latched */
        ok &= mp_key_latched(1) == 1;                                           /* and does not free key 1 */
        press(1); release(1); ticks(5);
        ok &= !mp_key_latched(1);
        printf(ok ? "ok   a key with on/off is latched until the second press\n"
                  : "FAIL a key with on/off is latched until the second press\n");
        failures += !ok;
    }

    printf("%d failure(s)\n", failures);
    return failures != 0;
}
