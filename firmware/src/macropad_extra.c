/*
 * Macropad: extra storage for functions that do not fit into the fixed key record.
 *
 * One block of entries of different lengths, written by the PC as a whole (03 F4):
 *   header (8 bytes): 4D 01 hold_time(10 ms) double_click_time(10 ms) length_lo length_hi checksum 00
 *   entry:            layer(1..9) key(1..26) trigger arg kind sub count count x (pause_hi pause_lo value)
 * The length includes the header, the checksum is the sum of all bytes from byte 8 on.
 *
 *   03 F4 00 off_hi off_lo          read   -> 03 F4 00 off_hi off_lo n data
 *   03 F4 01 off_hi off_lo n data   write into the staging buffer (no answer)
 *   03 F4 02                        check, take over, save -> 03 F4 02 valid cap_lo cap_hi
 */
#include "system/includes.h"
#include "app_config.h"
#include "macropad.h"

#if CONFIG_APP_MACROPAD

static u8 pool[MP_POOL_SIZE];
static u8 stage[MP_POOL_SIZE];
static const u8 pool_ids[MP_POOL_PARTS] = {1, 3, 5, 42};

static int pool_valid(const u8 *p)
{
    int len = p[4] | (p[5] << 8);
    if (p[0] != 0x4D || p[1] != 1 || len < 8 || len > MP_POOL_SIZE) {
        return 0;
    }
    u8 sum = 0;
    for (int i = 8; i < len; i++) {
        sum += p[i];
    }
    if (sum != p[6]) {
        return 0;
    }
    int i = 8;
    while (i < len) {                   /* every entry has to lie completely inside */
        if (i + 7 > len || p[i] < 1 || p[i] > MP_LAYERS || p[i + 1] < 1 || p[i + 1] > MP_BTN_KEY
            || p[i + 6] > MP_MAX_MORE || i + 7 + 3 * p[i + 6] > len) {
            return 0;
        }
        i += 7 + 3 * p[i + 6];
    }
    return 1;
}

static void pool_clear(void)
{
    static const u8 head[8] = {0x4D, 1, MP_HOLD_DEFAULT, MP_DOUBLE_DEFAULT, 8, 0, 0, 0};
    memset(pool, 0, sizeof(pool));
    memcpy(pool, head, sizeof(head));
}

void mp_extra_load(void)
{
    for (int i = 0; i < MP_POOL_PARTS; i++) {
        if (syscfg_read(pool_ids[i], pool + i * MP_POOL_PART, MP_POOL_PART) != MP_POOL_PART) {
            pool_clear();
            break;
        }
    }
    if (!pool_valid(pool)) {
        pool_clear();
    }
    memcpy(stage, pool, sizeof(stage));
}

static int pool_save(void)
{
    int ok = 1;
    u8 check[MP_POOL_PART];
    for (int i = 0; i < MP_POOL_PARTS; i++) {
        const u8 *part = pool + i * MP_POOL_PART;
        if (syscfg_read(pool_ids[i], check, MP_POOL_PART) == MP_POOL_PART && !memcmp(check, part, MP_POOL_PART)) {
            continue;                   /* unchanged: spare the flash */
        }
        ok &= mp_cfg_write(pool_ids[i], (void *)part, MP_POOL_PART) == MP_POOL_PART
              && syscfg_read(pool_ids[i], check, MP_POOL_PART) == MP_POOL_PART
              && !memcmp(check, part, MP_POOL_PART);
    }
    return ok;
}

void mp_extra_reset(void)
{
    mp_keys_release_all();
    pool_clear();
    memcpy(stage, pool, sizeof(stage));
    pool_save();
}

/* from the USB interrupt: only into the staging buffer */
void mp_extra_stage(const u8 *r)
{
    int off = (r[3] << 8) | r[4], n = r[5];
    if (n <= 58 && off + n <= MP_POOL_SIZE) {
        memcpy(stage + off, r + 6, n);
    }
}

int mp_extra_commit(void)
{
    if (!pool_valid(stage)) {
        memcpy(stage, pool, sizeof(stage));
        return 0;
    }
    mp_keys_release_all();              /* nothing may point to old entries or stay pressed */
    int len = stage[4] | (stage[5] << 8);
    memset(stage + len, 0, sizeof(stage) - len);
    memcpy(pool, stage, sizeof(pool));
    return pool_save();
}

int mp_extra_read(int off, u8 *out, int max)
{
    int n = off < MP_POOL_SIZE ? MP_POOL_SIZE - off : 0;
    n = n > max ? max : n;
    memcpy(out, pool + off, n);
    return n;
}

/* arg < 0: any */
const u8 *mp_extra_find(u8 layer, u8 key, u8 trigger, int arg)
{
    int len = pool[4] | (pool[5] << 8);
    for (int i = 8; i + 7 <= len; i += 7 + 3 * pool[i + 6]) {
        if (pool[i] == layer + 1 && pool[i + 1] == key && pool[i + 2] == trigger
            && (arg < 0 || pool[i + 3] == arg)) {
            return pool + i;
        }
    }
    return NULL;
}

/* Combination that involves `key` and whose partner is pressed in `down` (one bit per key);
 * partner = -1: any combination with this key */
const u8 *mp_extra_combo(u8 layer, u8 key, int partner)
{
    int len = pool[4] | (pool[5] << 8);
    for (int i = 8; i + 7 <= len; i += 7 + 3 * pool[i + 6]) {
        if (pool[i] != layer + 1 || pool[i + 2] != MP_X_COMBO) {
            continue;
        }
        u8 a = pool[i + 1], b = pool[i + 3];
        if ((a == key && (partner < 0 || b == partner)) || (b == key && (partner < 0 || a == partner))) {
            return pool + i;
        }
    }
    return NULL;
}

u8 mp_extra_hold_ticks(void)
{
    return pool[2] ? pool[2] : MP_HOLD_DEFAULT;
}

u8 mp_extra_double_ticks(void)
{
    return pool[3] ? pool[3] : MP_DOUBLE_DEFAULT;
}

#endif
