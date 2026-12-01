/* Platzhalter fuer den Bluetooth-Teil des SDK (die Bluetooth-Bibliotheken werden nicht gelinkt, siehe sdk.patch).
 *
 * Die Firmware nutzt kein Bluetooth. Ohne die Bibliotheken fehlen dem Linker diese Funktionen. Aufrufer:
 *   - bt_max_pwr_set, lp_winsize_init: apps/hid/modules/user_cfg.c beim Start (Sendeleistung, Energiesparfenster
 *     des Funks; ohne Funk ohne Wirkung)
 *   - bt_updata_*, *_update_handle, lmp_update_*, reg_revic_buf_addr, btctrler_testbox_update_msg_handle_register:
 *     der Update-Teil der geschlossenen Bibliothek update.a, der ein Update ueber Bluetooth entgegennimmt
 *   - check_update_param_len: nur in update.c, nur mit Debug und Bluetooth eingeschaltet
 *   - get_random_number, sdp_pnp_service_data: Bluetooth-Adresse und Dienstverzeichnis
 * Die Firmware baut mit und ohne diese Dateien ein Programm, das sich nur um diese Teile unterscheidet; sie
 * laeuft auf dem Geraet. Ein Aufruf aus anderem Code wuerde ohne Fehlermeldung ins Leere laufen: wer solchen
 * Code ergaenzt, muss hier eine richtige Funktion einsetzen.
 */
extern volatile unsigned long jiffies;                  /* Systemzaehler des SDK */

void bt_max_pwr_set(unsigned char a, unsigned char b, unsigned char c, unsigned char d) { (void)a; (void)b; (void)c; (void)d; }
void lp_winsize_init(void *lp) { (void)lp; }

/* nicht zufaellig im kryptografischen Sinn, aber nie dieselbe Folge: Zaehlerstand und ein xorshift */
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
