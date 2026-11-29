/*
 * Makropad: 16 RGB-LEDs (WS2812-artig) an PA5 ueber LEDC0.
 * LED-Timing: TIX 0x17060617, RSTX 20000 << 8, Takt 42 ns.
 * LED-Nummer = Tasten-ID - 1, Raster 4 x 4 zeilenweise. Puffer in der Reihenfolge G, R, B.
 * Ebenen-Anzeige: 3 RGB-LEDs derselben Art an PA9 ueber LEDC1 (ind_kick). Versorgt aus der Ladeschaltung des
 * Chips, nur solange die Ebenentaste gedrueckt ist; darum jede Millisekunde neu gesendet.
 */
#include "system/includes.h"
#include "app_config.h"
#include "asm/ledc.h"
#include "macropad.h"
#include "asm/power_interface.h"
#include "asm/power/p33.h"
#include "asm/charge.h"
#include "asm/gpio.h"

#if CONFIG_APP_MACROPAD

extern void ledc_init(const struct ledc_platform_data *arg);
extern void ledc_send_rgbbuf(u8 index, u8 *rgbbuf, u32 led_num, u16 again_cnt);

#define GRID 4

static const struct ledc_platform_data mp_ledc = {
    .index = 0,
    .port = IO_PORTA_05,
    .idle_level = 0,
    .out_inv = 0,
    .bit_inv = 1,
    .t_unit = t_42ns,
    .t1h_cnt = 24,
    .t1l_cnt = 7,
    .t0h_cnt = 7,
    .t0l_cnt = 24,
    .t_rest_cnt = 20000,
    .cbfun = NULL,
};

/* Ebenen-Anzeige an PA9 ueber LEDC1: gleiches Timing wie die Tasten, Pause 300 us */
static const struct ledc_platform_data ind_ledc = {
    .index = 1,
    .port = IO_PORTA_09,
    .idle_level = 0,
    .out_inv = 0,
    .bit_inv = 1,
    .t_unit = t_42ns,
    .t1h_cnt = 24,
    .t1l_cnt = 7,
    .t0h_cnt = 7,
    .t0l_cnt = 24,
    .t_rest_cnt = 7200,
    .cbfun = NULL,
};

#define IND_LEDS 3
/* G, R, B. Zwei Bilder im Wechsel: Blau braucht die hoechste Spannung und geht aus, sobald an der schwachen
   Versorgung eine weitere Farbe Strom zieht. Mischfarben mit Blau werden darum aufgeteilt (A: Rot/Gruen, B: Blau)
   und jede Millisekunde abwechselnd gesendet; das Auge mischt sie wieder. */
#define IND_ROW 12                      /* IND_LEDS * 3, auf 4 Bytes aufgerundet: jedes Bild liegt fuer den DMA ausgerichtet */
static u8 ind_out[2][IND_ROW] __attribute__((aligned(4)));
static volatile u8 ind_split;           /* 1 = A und B abwechselnd, 0 = nur A */
static volatile u32 ind_live_ttl[IND_LEDS];     /* Farben vom PC je Ebenen-LED, wie live_ttl */
static u8 ind_live_rgb[IND_LEDS][3];

static u8 buf[MP_LEDS * 3];             /* G, R, B */
static u8 show;                         /* angezeigte Ebene (letzte Lichtnachricht oder Ebenenwechsel) */
static u8 dirty;
static u16 phase;
static s8 cross_key = -1, cross_d;      /* Modus 3 */
static u8 cross_step;
static u32 effect_pos;                  /* Fortschritt der laufenden Effekte */
static u32 idle_ticks;
static u16 preview_ticks;               /* > 0: Vorschau laeuft; die echte Einstellung liegt in preview_keep */
static u8 preview_layer, preview_mode_keep;
static u8 preview_keep[MP_LEDS][3];
static u8 heat[MP_LEDS];                /* je Taste: Zustand der neuen Effekte */
static int ripple_t = -1, ripple_key;   /* Wasserwelle: Takte seit dem Druck */
static int drop_y[GRID] = {-1, -1, -1, -1};     /* Regen: Hoehe je Spalte in Zehntel-Reihen */
static u32 rnd_state = 0x5a17;
static u16 flash_ticks;                 /* > 0: Ebenenanzeige */
static u8 sent[MP_LEDS * 3];            /* zuletzt gesendet */
static u8 out[MP_LEDS * 3];             /* G, R, B: was gesendet wird */
/* Farben vom PC: je Taste; ttl in Takten, 0 = Taste nicht ueberlagert */
static volatile u32 live_ttl[MP_LEDS];
static u8 live_rgb[MP_LEDS][3];
#define LIVE_FOREVER    0xFFFFFFFF
static u16 anim_tick;                   /* > 0: Startanimation laeuft (Takte seit Beginn + 1) */

static void set(int led, u8 r, u8 g, u8 b)
{
    buf[led * 3 + 0] = g;
    buf[led * 3 + 1] = r;
    buf[led * 3 + 2] = b;
    dirty = 1;
}

static void wheel(u16 h, u8 *r, u8 *g, u8 *b);

/* Einstellungen des laufenden Effekts */
static const u8 *fx(void)
{
    return mp_fx[mp_light_mode[show] < MP_LIGHT_COUNT ? mp_light_mode[show] : 0];
}

static int fx_speed(void)
{
    int v = fx()[MP_FX_SPEED] ? fx()[MP_FX_SPEED] : mp_settings[MP_SET_SPEED] ? mp_settings[MP_SET_SPEED] : 5;
    return v > 10 ? 10 : v;
}

static int fx_size(void)
{
    int v = fx()[MP_FX_SIZE] ? fx()[MP_FX_SIZE] : 5;
    return v > 10 ? 10 : v;
}

/* Farbe einer Taste fuer den laufenden Effekt: Tastenfarbe, eine Farbe oder Regenbogen */
static void key_color(int led, u8 *r, u8 *g, u8 *b)
{
    if (fx()[MP_FX_COLOR] == 1) {
        *r = fx()[MP_FX_R];
        *g = fx()[MP_FX_G];
        *b = fx()[MP_FX_B];
    } else if (fx()[MP_FX_COLOR] == 2) {
        wheel(((led / 4 + led % 4) * 96 + effect_pos / 8) % 768, r, g, b);
    } else {
        const u8 *c = mp_colors[show][led];
        *r = c[0];
        *g = c[1];
        *b = c[2];
    }
}

static void set_color(int led)
{
    u8 r, g, b;
    key_color(led, &r, &g, &b);
    set(led, r, g, b);
}

static void clear(void)
{
    memset(buf, 0, sizeof(buf));
    dirty = 1;
}

/* Farbkreis 0..767 -> R, G, B */
static void wheel(u16 h, u8 *r, u8 *g, u8 *b)
{
    h %= 768;
    u8 x = h & 0xff;
    switch (h >> 8) {
    case 0:  *r = 255 - x; *g = x;       *b = 0;       break;
    case 1:  *r = 0;       *g = 255 - x; *b = x;       break;
    default: *r = x;       *g = 0;       *b = 255 - x; break;
    }
}

/*
 * Startanimation: eine Welle laeuft ueber die Tasten, beliebig oft abwechselnd hin und her. Jede Taste hat je nach Muster eine
 * Position 0..max; die Front laeuft darueber, dahinter leuchtet es schwaecher nach. Alle Werte in mp_settings.
 */
static u8 clamp_set(int nr, u8 lo, u8 hi)
{
    u8 v = mp_settings[nr];
    return v < lo ? lo : v > hi ? hi : v;
}

static int anim_pos(int led, int pattern)
{
    int row = led / GRID, col = led % GRID;
    switch (pattern) {
    case 1:  return col;
    case 2:  return row;
    case 3: {                           /* von der Mitte nach aussen: 0 innen, 2 Ecken */
        int dr = row < 2 ? 1 - row : row - 2, dc = col < 2 ? 1 - col : col - 2;
        return dr + dc;
    }
    case 4:  return (row & 1) ? row * GRID + (GRID - 1 - col) : led;    /* Schlangenlinie */
    default: return row + col;          /* diagonal von oben links */
    }
}

static void anim_frame(void)
{
    int step = clamp_set(MP_SET_ANIM_STEP, 2, 30);
    int tail = clamp_set(MP_SET_ANIM_TAIL, 0, 6) * 10;
    int pattern = clamp_set(MP_SET_ANIM_PATTERN, 0, 4);
    int color = clamp_set(MP_SET_ANIM_COLOR, 0, 2);
    int bright = clamp_set(MP_SET_ANIM_BRIGHT, 5, 100);
    int runs = mp_settings[MP_SET_ANIM_RUNS] ? clamp_set(MP_SET_ANIM_RUNS, 1, 10) : 2;
    static const u8 maxima[5] = {2 * (GRID - 1), GRID - 1, GRID - 1, 2, MP_LEDS - 1};
    int last = maxima[pattern] * 10;
    int front = (anim_tick - 1) * 10 / step;                 /* in Zehntel-Schritten */
    if (front >= runs * last + tail + 10) {
        anim_tick = 0;
        mp_led_show_layer(mp_layer);
        return;
    }
    for (int i = 0; i < MP_LEDS; i++) {
        int p = anim_pos(i, pattern) * 10;
        int level = 0;
        for (int k = 0; k < runs; k++) {
            /* Zeitpunkt, zu dem die Front im Lauf k diese Position erreicht (ungerade Laeufe: rueckwaerts) */
            int behind = front - (k * last + ((k & 1) ? last - p : p));
            int v = behind < -10 ? 0 : behind < 0 ? (10 + behind) * 255 / 10
                    : behind < tail + 1 ? (tail + 1 - behind) * 255 / (tail + 1) : 0;
            if (v > level) {
                level = v;
            }
        }
        u8 r, g, b;
        if (color == 1) {
            r = mp_settings[MP_SET_ANIM_R];
            g = mp_settings[MP_SET_ANIM_G];
            b = mp_settings[MP_SET_ANIM_B];
        } else if (color == 2) {
            wheel(p * 768 / (last + 10), &r, &g, &b);
        } else {
            r = mp_colors[mp_layer][i][0];
            g = mp_colors[mp_layer][i][1];
            b = mp_colors[mp_layer][i][2];
        }
        level = level * bright / 100;
        set(i, r * level / 255, g * level / 255, b * level / 255);
    }
    anim_tick++;
}

void mp_led_start_anim(void)
{
    cross_key = -1;
    clear();
    anim_tick = 1;
}

static u32 rnd(void)
{
    rnd_state ^= rnd_state << 13;
    rnd_state ^= rnd_state >> 17;
    rnd_state ^= rnd_state << 5;
    return rnd_state;
}

/* Taste in ihrer Farbe mit Helligkeit 0..255 */
static void set_level(int led, int level)
{
    u8 r, g, b;
    key_color(led, &r, &g, &b);
    set(led, r * level / 255, g * level / 255, b * level / 255);
}

/* die neuen Effekte, ein Takt */
static void extra_effect(int mode, int speed)
{
    u8 r, g, b;
    switch (mode) {
    case MP_LIGHT_BREATHE: {
        int t = (effect_pos / 2) % 512;                 /* Dreieck */
        int up = t < 256 ? t : 511 - t;
        for (int i = 0; i < MP_LEDS; i++) {
            int floor = (10 - fx_size()) * 22 + 4;      /* Groesse = Tiefe: wie dunkel es wird */
            set_level(i, floor + up * up * (255 - floor) / 65025);
        }
        break;
    }
    case MP_LIGHT_RIPPLE:
        if (ripple_t < 0) {
            break;
        }
        {
            int radius = ripple_t++ * speed / 3;        /* Zehntel-Tasten */
            for (int i = 0; i < MP_LEDS; i++) {
                int dy = i / GRID - ripple_key / GRID, dx = i % GRID - ripple_key % GRID;
                dy = dy < 0 ? -dy : dy;
                dx = dx < 0 ? -dx : dx;
                int dist = (dx > dy ? dx * 10 + dy * 4 : dy * 10 + dx * 4);   /* rund genaehert */
                int off = radius - dist;
                off = off < 0 ? -off : off;
                int width = fx_size() * 2 + 2;
                set_level(i, off < width ? 255 - off * 255 / width : 0);
            }
            if (radius > 60) {
                ripple_t = -1;
                clear();
            }
        }
        break;
    case MP_LIGHT_REACT:
        for (int i = 0; i < MP_LEDS; i++) {
            int base = fx_size() * 8 - 4;
            set_level(i, heat[i] > base ? heat[i] : base);
            heat[i] = heat[i] > speed ? heat[i] - speed : 0;
        }
        break;
    case MP_LIGHT_TWINKLE:
        if (rnd() % 100 < (u32)fx_size() * 3) {
            heat[rnd() % MP_LEDS] = 255;
        }
        for (int i = 0; i < MP_LEDS; i++) {
            set_level(i, heat[i] * heat[i] / 255);
            heat[i] = heat[i] > speed ? heat[i] - speed : 0;
        }
        break;
    case MP_LIGHT_COMET: {
        int head = (effect_pos / 3) % (MP_LEDS * 10);   /* Zehntel-Felder entlang der Schlangenlinie */
        for (int i = 0; i < MP_LEDS; i++) {
            int row = i / GRID, step = (row & 1) ? row * GRID + (GRID - 1 - i % GRID) : i;
            int behind = (head - step * 10 + MP_LEDS * 10) % (MP_LEDS * 10);
            int tail = fx_size() * 10;
            set_level(fx()[MP_FX_REVERSE] ? MP_LEDS - 1 - i : i,
                      behind < tail ? (tail - behind) * 255 / tail : 0);
        }
        break;
    }
    case MP_LIGHT_RAIN:
        if (rnd() % 100 < (u32)speed * 2) {
            int col = rnd() % GRID;
            if (drop_y[col] < 0) {
                drop_y[col] = 0;
            }
        }
        for (int i = 0; i < MP_LEDS; i++) {
            int y = drop_y[i % GRID], behind = y - (i / GRID) * 10;
            int tail = fx_size() * 4;
            set_level(fx()[MP_FX_REVERSE] ? (GRID - 1 - i / GRID) * GRID + i % GRID : i,
                      y >= 0 && behind >= -4 && behind < tail ? (behind < 0 ? 255 : (tail - behind) * 255 / tail) : 0);
        }
        for (int col = 0; col < GRID; col++) {
            if (drop_y[col] >= 0) {
                drop_y[col] += (speed + 2) / 3;
                if (drop_y[col] > GRID * 10 + 40) {
                    drop_y[col] = -1;
                }
            }
        }
        break;
    case MP_LIGHT_CYCLE:
        wheel((effect_pos / 3) % 768, &r, &g, &b);
        for (int i = 0; i < MP_LEDS; i++) {
            set(i, r, g, b);
        }
        break;
    case MP_LIGHT_HEAT:                                 /* kalt = blau, warm = gruen, heiss = rot */
        for (int i = 0; i < MP_LEDS; i++) {
            int h = heat[i];
            if (!h) {
                set(i, 0, 0, 6);
            } else if (h < 128) {
                set(i, 0, h * 2, 255 - h * 2);
            } else {
                set(i, (h - 128) * 2, 255 - (h - 128) * 2, 0);
            }
            if (heat[i] && !(idle_ticks % (u32)(fx_size() * 3))) {     /* Groesse = wie lange die Waerme bleibt */
                heat[i]--;
            }
        }
        break;
    default:
        break;
    }
}

/* echte Beleuchtung der Ebene zuruecksetzen, falls eine Vorschau sie ueberdeckt */
static void preview_restore(void)
{
    if (preview_ticks) {
        preview_ticks = 0;
        mp_light_mode[preview_layer] = preview_mode_keep;
        memcpy(mp_colors[preview_layer], preview_keep, sizeof(preview_keep));
    }
}

void mp_led_show_layer(u8 layer)
{
    if (preview_ticks && layer != preview_layer) {
        preview_restore();
    }
    memset(heat, 0, sizeof(heat));
    ripple_t = -1;
    for (int i = 0; i < GRID; i++) {
        drop_y[i] = -1;
    }
    anim_tick = 0;                      /* Ebenenwechsel oder neues Licht beendet die Animation */
    show = layer < MP_LAYERS ? layer : 0;
    cross_key = -1;
    clear();
    if (mp_light_mode[show] == MP_LIGHT_STATIC) {
        for (int i = 0; i < MP_LEDS; i++) {
            set_color(i);
        }
    }
}

void mp_led_key_pressed(u8 key)
{
    int led = key - 1;
    if (anim_tick) {                    /* Tastendruck beendet die Animation */
        mp_led_show_layer(mp_layer);
    }
    switch (mp_light_mode[show]) {
    case MP_LIGHT_PRESSED:
        set_color(led);
        break;
    case MP_LIGHT_RIPPLE:
        ripple_key = led;
        ripple_t = 0;
        break;
    case MP_LIGHT_REACT:
        heat[led] = 255;
        break;
    case MP_LIGHT_HEAT:
        heat[led] = heat[led] > 215 ? 255 : heat[led] + 40;
        break;
    case MP_LIGHT_CROSS:
        clear();
        set_color(led);
        cross_key = led;
        cross_d = 0;
        cross_step = 0;
        break;
    default:
        break;
    }
}

void mp_led_preview(u8 seconds, u8 mode, const u8 *rgb)
{
    preview_restore();
    if (seconds && mode <= MP_LIGHT_LAST) {
        preview_layer = mp_layer;
        preview_mode_keep = mp_light_mode[mp_layer];
        memcpy(preview_keep, mp_colors[mp_layer], sizeof(preview_keep));
        mp_light_mode[mp_layer] = mode;
        memcpy(mp_colors[mp_layer], rgb, sizeof(preview_keep));
        preview_ticks = seconds * 100;
    }
    flash_ticks = 0;
    mp_led_activity();
    mp_led_show_layer(mp_layer);
}

void mp_led_layer_flash(void)
{
    flash_ticks = mp_settings[MP_SET_FLASH] * 10;
}

void mp_led_refresh(void)
{
    if (!anim_tick) {
        mp_led_show_layer(mp_layer);
    }
}

void mp_led_activity(void)
{
    idle_ticks = 0;
}

/* op 0: alle Ueberlagerungen weg, 1: Taste (1..16) in Farbe, ttl Sekunden (0 = bis zum Loeschen), 2: Taste frei */
void mp_led_live(u8 op, u8 key, u8 r, u8 g, u8 b, u8 ttl)
{
    if (op == 0) {
        for (int i = 0; i < MP_LEDS; i++) {
            live_ttl[i] = 0;
        }
        for (int i = 0; i < IND_LEDS; i++) {
            ind_live_ttl[i] = 0;
        }
        return;
    }
    if (key < 1 || key > MP_LEDS + IND_LEDS) {
        return;
    }
    /* 1..16 = Tasten, 17..19 = Ebenen-LEDs 1..3 */
    volatile u32 *left = key <= MP_LEDS ? &live_ttl[key - 1] : &ind_live_ttl[key - 1 - MP_LEDS];
    u8 *rgb = key <= MP_LEDS ? live_rgb[key - 1] : ind_live_rgb[key - 1 - MP_LEDS];
    if (op == 1) {
        rgb[0] = r;
        rgb[1] = g;
        rgb[2] = b;
        *left = ttl ? ttl * 100 : LIVE_FOREVER;
    } else if (op == 2) {
        *left = 0;
    }
}

static void out_set(int led, int r, int g, int b)
{
    out[led * 3 + 0] = g;
    out[led * 3 + 1] = r;
    out[led * 3 + 2] = b;
}

/*
 * Ebenen-Anzeige: Ebene 1, 2, 3 = LED 1, 2, 3; ab Ebene 4 wieder von vorn (4 = LED 1 ...). Die LED leuchtet in der
 * Farbe der Ebene, die anderen sind aus; der PC kann jede der drei mit einer eigenen Farbe ueberlagern. Gesendet wird jede Millisekunde (ind_kick): die LEDs sind ohne gedrueckte
 * Ebenentaste stromlos und brauchen nach jedem Einschalten neue Daten.
 */
static void ind_flush(int bright)
{
    const u8 *layer_rgb = &mp_settings[MP_SET_LAYER_RGB + 3 * (mp_layer < MP_LAYERS ? mp_layer : 0)];
    u8 next[2][IND_ROW];
    memset(next, 0, sizeof(next));
    u8 warm = 0, blue = 0;                              /* irgendwo Rot/Gruen bzw. Blau an? */
    for (int i = 0; i < IND_LEDS; i++) {
        const u8 *c = NULL;
        if (ind_live_ttl[i]) {                          /* Farbe vom PC geht vor, auch bei "aus" */
            c = ind_live_rgb[i];
            if (ind_live_ttl[i] != LIVE_FOREVER) {
                ind_live_ttl[i]--;
            }
        } else if (mp_settings[MP_SET_INDICATOR] != 1 && i == mp_layer % IND_LEDS) {    /* 1 = abgeschaltet */
            c = layer_rgb;
        }
        if (c) {
            next[0][i * 3 + 0] = c[1] * bright / 100;
            next[0][i * 3 + 1] = c[0] * bright / 100;
            next[1][i * 3 + 2] = c[2] * bright / 100;
            warm |= next[0][i * 3 + 0] | next[0][i * 3 + 1];
            blue |= next[1][i * 3 + 2];
        }
    }
    u8 split = warm && blue;                            /* alle LEDs haengen an derselben Versorgung */
    if (!split) {
        for (int i = 0; i < IND_LEDS; i++) {
            next[0][i * 3 + 2] = next[1][i * 3 + 2];
        }
    }
    memcpy(ind_out, next, sizeof(ind_out));
    ind_split = split;
}

/* jede Millisekunde (Zeitgeber-Interrupt): LEDC1 neu starten, sobald die vorige Ausgabe fertig ist; wartet nie.
   Die Hardware erzeugt das Timing selbst, andere Interrupts koennen es nicht stoeren. */
static u8 ind_started;

AT_VOLATILE_RAM_CODE
static void ind_kick(void *priv)
{
    if (ind_started && !(JL_LEDC1->CON & BIT(7))) {
        return;                                         /* sendet noch */
    }
    static u8 frame;
    frame = ind_split ? !frame : 0;
    JL_LEDC1->CON |= BIT(6);                            /* Fertig-Merker loeschen */
    JL_LEDC1->ADR = (u32)ind_out[frame];
    JL_LEDC1->FD = IND_LEDS * 3 * 8;
    JL_LEDC1->LP = 0;
    JL_LEDC1->CON &= ~BIT(5);                           /* ohne Interrupt */
    JL_LEDC1->CON |= BIT(0);
    ind_started = 1;
}

/* Endbild zusammensetzen: Effekt oder Ebenenanzeige, Ruhezustand, Helligkeit, darueber die Farben vom PC */
static void led_flush(void)
{
    int bright = mp_settings[MP_SET_BRIGHT] ? mp_settings[MP_SET_BRIGHT] : 100;
    u8 sec = mp_settings[MP_SET_IDLE_SEC];
    sec = sec >= 100 && sec < 160 ? sec - 100 : 0;
    u32 limit = mp_settings[MP_SET_IDLE] * 6000 + sec * 100;   /* Minuten und Sekunden in Takten */
    int dark = limit && idle_ticks >= limit;
    if (bright > 100) {
        bright = 100;
    }
    if (fx()[MP_FX_BRIGHT] && fx()[MP_FX_BRIGHT] < 100 && !anim_tick && !flash_ticks) {
        bright = bright * fx()[MP_FX_BRIGHT] / 100;
    }
    memcpy(out, buf, sizeof(out));
    if (flash_ticks) {
        flash_ticks--;
        const u8 *c = &mp_settings[MP_SET_LAYER_RGB + 3 * mp_layer];
        for (int i = 0; i < MP_LEDS; i++) {             /* Taste mit der Ebenennummer hell, der Rest schwach */
            int div = i == mp_layer ? 1 : 6;
            out_set(i, c[0] / div, c[1] / div, c[2] / div);
        }
    }
    if (dark) {
        memset(out, 0, sizeof(out));
    }
    for (int i = 0; i < MP_LEDS; i++) {
        if (live_ttl[i]) {
            out_set(i, live_rgb[i][0], live_rgb[i][1], live_rgb[i][2]);
            if (live_ttl[i] != LIVE_FOREVER) {
                live_ttl[i]--;
            }
        }
    }
    if (bright < 100) {
        for (int i = 0; i < sizeof(out); i++) {
            out[i] = out[i] * bright / 100;
        }
    }
    if (dirty || memcmp(out, sent, sizeof(out))) {
        dirty = 0;
        memcpy(sent, out, sizeof(out));
        ledc_send_rgbbuf(0, sent, MP_LEDS, 0);
    }
    ind_flush(bright);
}

void mp_led_init(void)
{
    ledc_init(&mp_ledc);
    /* Die Ebenen-LEDs bekommen ihren Strom (ueber die Ebenentaste) aus dem Ausgang der Ladeschaltung des Chips.
       Ohne sie kommt dort nur eine Restspannung an: genug fuer Rot, kaum fuer Gruen, nicht fuer Blau. Ein Akku ist
       nicht verbaut; die Ladeschaltung dient hier nur als Versorgung. Ihre Stromgrenze muss fuer mehrere Farben
       zugleich reichen (je Farbe etwa 12 mA): mit der kleinsten Stufe (20 mA) wird z. B. Pink nur rot. */
    CHARGE_FULL_V_SEL(CHARGE_FULL_V_4222);
    CHARGE_mA_SEL(CHARGE_mA_180);
    CHARGE_EN(1);
    ledc_init(&ind_ledc);
    usr_timer_add(NULL, ind_kick, 1, 1);
    mp_led_show_layer(mp_layer);
    if (mp_settings[MP_SET_BOOT_ANIM]) {
        mp_led_start_anim();
    }
}

void mp_led_tick(void)
{
    u8 r, g, b;
    int speed = fx_speed();
    effect_pos += speed;
    phase = effect_pos / 5;
    if (preview_ticks) {
        if (preview_ticks == 1) {
            preview_restore();
            mp_led_show_layer(mp_layer);
        } else {
            preview_ticks--;
            idle_ticks = 0;
            if (preview_ticks % 70 == 0) {      /* Effekte, die auf Tasten reagieren: Druck vorspielen */
                static const u8 demo[] = {6, 11, 1, 16, 7, 4, 13, 10};
                static u8 next;
                mp_led_key_pressed(demo[next++ % sizeof(demo)]);
            }
        }
    }
    if (idle_ticks < 0x7FFFFFFF) {
        idle_ticks++;
    }
    if (anim_tick) {
        idle_ticks = 0;
        anim_frame();
        led_flush();
        return;
    }
    switch (mp_light_mode[show]) {
    case MP_LIGHT_PRESSED:              /* verblassen: pro Takt etwas dunkler, unter 5 aus */
        for (int i = 0; i < sizeof(buf); i++) {
            if (buf[i]) {
                static const u8 fade[10] = {16, 9, 5, 3, 2, 2, 1, 1, 1, 1};     /* Groesse = Nachleuchten */
                u8 step = fade[fx_size() - 1];
                buf[i] = buf[i] > step + 2 ? buf[i] - step : 0;
                dirty = 1;
            }
        }
        break;
    case MP_LIGHT_CROSS:                /* Kreuz waechst alle 60 ms um eine Taste */
        if (cross_key < 0 || ++cross_step < 30 / speed) {
            break;
        }
        cross_step = 0;
        cross_d++;
        if (fx_size() < 4) {                    /* kleine Groesse: nur der aktuelle Rand, ohne Spur */
            clear();
        }
        if (cross_d >= GRID) {
            clear();
            cross_key = -1;
            break;
        }
        {
            int row = cross_key / GRID, col = cross_key % GRID;
            int pos[4][2] = {{row, col + cross_d}, {row, col - cross_d}, {row + cross_d, col}, {row - cross_d, col}};
            for (int i = 0; i < 4; i++) {
                if (pos[i][0] >= 0 && pos[i][0] < GRID && pos[i][1] >= 0 && pos[i][1] < GRID) {
                    set_color(pos[i][0] * GRID + pos[i][1]);
                }
            }
        }
        break;
    case MP_LIGHT_NEON:                 /* alle LEDs laufen versetzt durch den Farbkreis */
        for (int i = 0; i < MP_LEDS; i++) {
            wheel((fx()[MP_FX_REVERSE] ? 768 - (phase * 4) % 768 : phase * 4) + i * fx_size() * 10, &r, &g, &b);
            set(i, r, g, b);
        }
        break;
    case MP_LIGHT_WAVE:                 /* Farbverlauf spaltenweise */
        for (int i = 0; i < MP_LEDS; i++) {
            wheel((fx()[MP_FX_REVERSE] ? 768 - (phase * 4) % 768 : phase * 4) + (i % GRID) * fx_size() * 19, &r, &g, &b);
            set(i, r, g, b);
        }
        break;
    default:
        extra_effect(mp_light_mode[show], speed);
        break;
    }
    led_flush();
}

#endif
