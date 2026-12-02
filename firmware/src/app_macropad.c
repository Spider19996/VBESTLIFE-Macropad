/*
 * Macropad: application. Starts USB, keys and LEDs and calls the modules every 10 ms.
 * Structure like examples/idle/app_idle.c.
 */
#include "system/app_core.h"
#include "system/includes.h"
#include "server/server_core.h"
#include "app_config.h"
#include "app_action.h"
#include "macropad.h"

#if CONFIG_APP_MACROPAD

#if TCFG_USER_EDR_ENABLE || TCFG_USER_BLE_ENABLE
#error "Makropad-Firmware: erste Version ohne Bluetooth (Board-Konfiguration pruefen)"
#endif

static void mp_tick(void *priv)
{
    mp_keys_tick();
    mp_config_tick();
    mp_led_tick();
}

static void mp_app_start(void)
{
    clk_set("sys", BT_NORMAL_HZ);
    mp_config_load();
    mp_led_init();
    mp_keys_init();
    mp_usb_init();
    sys_timer_add(NULL, mp_tick, 10);
}

/* never enter power saving: the matrix has to be scanned all the time */
static u8 mp_idle_query(void)
{
    return 0;
}

REGISTER_LP_TARGET(app_macropad_lp_target) = {
    .name = "app_macropad",
    .is_idle = mp_idle_query,
};

static int mp_event_handler(struct application *app, struct sys_event *event)
{
    return false;
}

static int mp_state_machine(struct application *app, enum app_state state, struct intent *it)
{
    if (state == APP_STA_START && it && it->action == ACTION_MACROPAD_MAIN) {
        mp_app_start();
    }
    return 0;
}

static const struct application_operation app_macropad_ops = {
    .state_machine  = mp_state_machine,
    .event_handler  = mp_event_handler,
};

REGISTER_APPLICATION(app_macropad) = {
    .name   = "macropad",
    .action = ACTION_MACROPAD_MAIN,
    .ops    = &app_macropad_ops,
    .state  = APP_STA_DESTROY,
};

#endif
