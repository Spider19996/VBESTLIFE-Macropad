/*
 * Tests how the firmware stores its settings: the real macropad_config.c and macropad_extra.c against a simulated
 * settings flash. "Replugging" clears the RAM and loads everything again.   Run: python3 firmware/tests/run.py
 */
#include <stdio.h>
#include <stdlib.h>
#include "macropad_extra.c"
#include "macropad_config.c"

/* ---- simulated settings flash ------------------------------------------ */
static u8 flash[64][512];
static int flash_len[64];
static int capacity = 1 << 20;          /* bytes all entries together may take */
int syscfg_read(u16 id, void *b, u16 n)
{
    if (!flash_len[id] || flash_len[id] > n) {
        return -1;
    }
    memcpy(b, flash[id], flash_len[id]);
    return flash_len[id];
}
int syscfg_write(u16 id, const void *b, u16 n)
{
    int used = n;
    for (int i = 0; i < 64; i++) {
        used += i == id ? 0 : flash_len[i];
    }
    if (id < 1 || id > 49 || (id >= 45 && id <= 47) || n > 512 || used > capacity) {
        return -251;                    /* 45..47: the SDK does not keep them */
    }
    memcpy(flash[id], b, n);
    flash_len[id] = n;
    return n;
}
void vm_check_all(unsigned char level) {}
void go_mask_usb_updata(void) {}
void mp_keys_release_all(void) {}
u8 text_begin[1], text_end[1], HEAP_BEGIN[1], HEAP_END[1], RAM0_BEG[1], RAM0_END[1];
u32 pmalloc_get_unused_pages(void) { return 0; }
int clk_get(const char *name) { return 0; }
int mp_usb_send_config(const u8 *r) { return 1; }
void mp_led_preview(u8 s, u8 m, const u8 *rgb) {}
void mp_led_show_layer(u8 l) {}
void mp_led_live(u8 op, u8 k, u8 r, u8 g, u8 b, u8 t, u8 s) {}
void mp_led_start_anim(void) {}
void mp_led_refresh(void) {}
void mp_set_layer(u8 l) { mp_layer = l; }

static int failures;
static void expect(const char *what, int ok)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    failures += !ok;
}

static void replug(void)
{
    memset(mp_keys, 0xAA, sizeof(mp_keys));
    memset(mp_button, 0xAA, sizeof(mp_button));
    memset(mp_settings, 0xAA, sizeof(mp_settings));
    memset(layer_blob, 0, sizeof(layer_blob));
    memset(part_len, 0, sizeof(part_len));
    layer_migrate = 0;
    group_second = -1;
    dirty_layers = 0;
    save_errors = save_error_id = 0;
    mp_config_load();
}

static void send(const u8 *msg, int len)
{
    u8 pkt[65] = {0x03};
    memcpy(pkt + 1, msg, len);
    mp_config_rx(pkt);
}
static void ticks(int n)
{
    while (n--) {
        mp_config_tick();
    }
}
static void commit(void)
{
    u8 m[3] = {0xFD, 0xFE, 0xFF};
    send(m, 3);
    ticks(1);
}
/* bind `count` entries with the given first value to a key (layer 1..9, key 26 = layer button) */
static void bind_key(u8 layer, u8 key, u8 count, u8 value)
{
    u8 m[64] = {0xFD, key, layer, 1, 1, count};
    for (int i = 0; i < count; i++) {
        m[6 + 3 * i + 2] = value + i;
    }
    send(m, 6 + 3 * count);
}
static int has(u8 layer, u8 key, u8 count, u8 value)
{
    const struct mp_rec *r = key == MP_BTN_KEY ? &mp_button[layer - 1] : &mp_keys[layer - 1][key - 1];
    if (r->key != key || r->kind != 1 || r->count != count) {
        return 0;
    }
    for (int i = 0; i < count; i++) {
        if (r->entry[i][2] != (u8)(value + i)) {
            return 0;
        }
    }
    return 1;
}
static int empty_layer(u8 layer)
{
    for (int k = 0; k < MP_KEYS; k++) {
        if (mp_keys[layer - 1][k].kind || mp_keys[layer - 1][k].key != k + 1) {
            return 0;
        }
    }
    return 1;
}

int main(void)
{
    replug();
    int ok = 1;
    for (int l = 1; l <= MP_LAYERS; l++) {
        ok &= empty_layer(l);
    }
    expect("empty flash: nothing assigned, layers 1..3 enabled", ok && mp_layer_mask == 0x07);

    for (int l = 1; l <= MP_LAYERS; l++) {
        bind_key(l, 1, 1, 10 + l);
        bind_key(l, 25, 3, 40 + l);
        bind_key(l, MP_BTN_KEY, 1, 70 + l);
    }
    commit();
    replug();
    ok = 1;
    for (int l = 1; l <= MP_LAYERS; l++) {
        ok &= has(l, 1, 1, 10 + l) && has(l, 25, 3, 40 + l) && has(l, MP_BTN_KEY, 1, 70 + l);
    }
    expect("all 9 layers and their layer button survive replugging", ok);

    bind_key(9, 2, 2, 90);
    commit();
    replug();
    expect("changing only layer 9 keeps layer 8", has(9, 2, 2, 90) && has(8, 1, 1, 18));
    bind_key(8, 2, 2, 95);
    commit();
    replug();
    expect("changing only layer 8 keeps layer 9", has(8, 2, 2, 95) && has(9, 2, 2, 90));

    for (int k = 1; k <= MP_KEYS; k++) {            /* longer than one part of 464 bytes */
        bind_key(2, k, MP_MAX_ENTRIES, k);
    }
    commit();
    replug();
    ok = 1;
    for (int k = 1; k <= MP_KEYS; k++) {
        ok &= has(2, k, MP_MAX_ENTRIES, k);
    }
    expect("a full layer spread over several parts", ok && has(3, 1, 1, 13));

    u8 mask[4] = {0xF6, 0xFE, 0xFF, 0x01};
    send(mask, 4);
    ticks(1);
    u8 set[4] = {0xF8, 1, MP_SET_INDICATOR, 2};
    send(set, 4);
    ticks(1);
    u8 colour[4] = {0xF8, 1, MP_SET_LAYER_RGB + 3 * 8 + 2, 77};
    send(colour, 4);
    ticks(1);
    replug();
    expect("mask with layer 9, layer LED setting and colour of layer 9 survive",
           mp_layer_mask == 0x1FF && mp_settings[MP_SET_INDICATOR] == 2
           && mp_settings[MP_SET_LAYER_RGB + 3 * 8 + 2] == 77);

    /* the format up to v20: 25 records of 58 bytes in 464 + 464 + 464 + 58 bytes */
    memset(flash_len, 0, sizeof(flash_len));
    static struct mp_rec old[MP_KEYS];
    for (int k = 0; k < MP_KEYS; k++) {
        old[k].key = k + 1;
    }
    old[4].kind = 1;
    old[4].sub = 1;
    old[4].count = 1;
    old[4].entry[0][2] = 55;
    for (int i = 0; i < 4; i++) {
        syscfg_write(MP_CFG_LAYER1 + i, (u8 *)old + 464 * i, i < 3 ? 464 : 58);
    }
    replug();
    ok = has(1, 5, 1, 55);
    ticks(MP_LAYERS);                               /* saved again in the compact format */
    expect("old layer format is read and stored compactly",
           ok && flash_len[MP_CFG_LAYER1] < 20 && flash_len[MP_CFG_LAYER1 + 1] == 1);
    replug();
    expect("... and still there after replugging", has(1, 5, 1, 55) && !layer_migrate);

    capacity = 0;
    for (int i = 0; i < 64; i++) {
        capacity += flash_len[i];
    }
    for (int k = 1; k <= MP_KEYS; k++) {
        bind_key(4, k, 10, k);
    }
    commit();
    expect("full flash is counted and reported as full",
           save_errors > 0 && (s16)(save_error_id >> 16) == -251);
    capacity = 1 << 20;
    bind_key(4, 1, 10, 1);
    commit();
    replug();
    ok = 1;
    for (int k = 1; k <= MP_KEYS; k++) {
        ok &= has(4, k, 10, k);
    }
    expect("with space again the next save stores everything", ok);

    printf("%d failure(s)\n", failures);
    return failures != 0;
}
