/* Stand-ins for the Bluetooth part of the SDK (the Bluetooth libraries are not linked, see sdk.patch).
 *
 * The firmware does not use Bluetooth. Without the libraries the linker misses these functions. Callers:
 *   - bt_max_pwr_set, lp_winsize_init: apps/hid/modules/user_cfg.c at start (transmit power, power saving window
 *     of the radio; no effect without the radio)
 *   - bt_updata_*, *_update_handle, lmp_update_*, reg_revic_buf_addr, btctrler_testbox_update_msg_handle_register:
 *     the update part of the closed library update.a, which receives an update over Bluetooth
 *   - check_update_param_len: only in update.c, only with debug and Bluetooth switched on
 *   - get_random_number, sdp_pnp_service_data: Bluetooth address and service directory
 * The firmware builds with and without these files into a program that differs only in these parts; it
 * runs on the device. A call from other code would silently do nothing: whoever adds such
 * code has to put a real function here.
 */
extern volatile unsigned long jiffies;                  /* system counter of the SDK */

void bt_max_pwr_set(unsigned char a, unsigned char b, unsigned char c, unsigned char d) { (void)a; (void)b; (void)c; (void)d; }
void lp_winsize_init(void *lp) { (void)lp; }

/* not random in the cryptographic sense, but never the same sequence: counter value and an xorshift */
int get_random_number(unsigned char *buf, int len)
{
    static unsigned int state = 0x2545F491u;
    for (int i = 0; i < len; i++) {
        state ^= (unsigned int)jiffies * 2654435761u;
        state ^= state << 13;
        state ^= state >> 17;
        state ^= state << 5;
        buf[i] = (unsigned char)state;
    }
    return 0;
}

int bt_updata_clr_flag(void) { return 0; }
int bt_updata_get_flag(void) { return 0; }
int bt_updata_control(void) { return 0; }
void __bt_updata_reset_bt_bredrexm_addr(void) {}
void __bt_updata_save_connection_info(void) {}
int check_update_param_len(void) { return 1; }
int ll_update_send_data_handle(void) { return 0; }
void register_ll_update_handle(void) {}
void unregister_ll_update_handle(void) {}
void lmp_update_init(void) {}
void lmp_update_exit(void) {}
void reg_revic_buf_addr(void) {}
void btctrler_testbox_update_msg_handle_register(void) {}
const unsigned char sdp_pnp_service_data[] = {0};
