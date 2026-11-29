/*
 * USB fuer die Makropad-Firmware.
 * Schnittstelle 1 (Tastatur, Maus, Medien): uebernommen aus examples/standard_keyboard/usb_hid_devices.c.
 * Schnittstelle 0 (Konfigurationskanal, Report 3): common/device/usb/device/custom_hid.c.
 */

#include "os/os_api.h"

#include "app_config.h"

#include "usb/device/usb_stack.h"
#include "usb/device/hid.h"
#include "usb_config.h"

#define LOG_TAG_CONST       USB
#define LOG_TAG             "[USB]"
#define LOG_ERROR_ENABLE
#define LOG_DEBUG_ENABLE
#define LOG_INFO_ENABLE
/* #define LOG_DUMP_ENABLE */
#define LOG_CLI_ENABLE
#include "debug.h"

#if CONFIG_APP_MACROPAD && TCFG_PC_ENABLE && TCFG_USB_SLAVE_USER_HID
static const u8 sHIDDescriptor[] = {

//HID
    //InterfaceDeszcriptor:
    USB_DT_INTERFACE_SIZE,     // Length
    USB_DT_INTERFACE,          // DescriptorType
    /* 0x04,                      // bInterface number */
    0x00,                       // bInterface number
    0x00,                      // AlternateSetting
    /* 0x01,                      // NumEndpoint */
    0x02,                        // NumEndpoint
    USB_CLASS_HID,             // Class = Human Interface Device
    0x00,                      // Subclass, 0 No subclass, 1 Boot Interface subclass
    0x00,                      // Procotol, 0 None, 1 Keyboard, 2 Mouse
    0x00,                      // Interface Name


    //HIDDescriptor:
    0x09,                      // bLength
    USB_HID_DT_HID,            // bDescriptorType, HID Descriptor
    0x01, 0x02,                // bcdHID, HID Class Specification release NO.
    0x00,                      // bCuntryCode, Country localization (=none)
    0x01,                       // bNumDescriptors, Number of descriptors to follow
    0x22,                       // bDescriptorType, Report Desc. 0x22, Physical Desc. 0x23
    0,//LOW(ReportLength)
    0, //HIGH(ReportLength)

    //EndpointDescriptor:
    USB_DT_ENDPOINT_SIZE,       // bLength
    USB_DT_ENDPOINT,            // bDescriptorType, Type
    USB_DIR_IN | HID_EP_IN,     // bEndpointAddress
    USB_ENDPOINT_XFER_INT,      // Interrupt
    LOBYTE(MAXP_SIZE_HIDIN), HIBYTE(MAXP_SIZE_HIDIN),// Maximum packet size
    0x01,     // Poll every 10msec seconds

//@Endpoint Descriptor:
    USB_DT_ENDPOINT_SIZE,       // bLength
    USB_DT_ENDPOINT,            // bDescriptorType, Type
    USB_DIR_OUT | HID_EP_OUT,   // bEndpointAddress
    USB_ENDPOINT_XFER_INT,      // Interrupt
    LOBYTE(MAXP_SIZE_HIDOUT), HIBYTE(MAXP_SIZE_HIDOUT),// Maximum packet size
    0x01,                       // bInterval, for high speed 2^(n-1) * 125us, for full/low speed n * 1ms */
};

static const u8 *hid_report_map;
static int hid_report_map_size = 0;
void usb_hid_set_repport_map(const u8 *map, int size)
{
    hid_report_map_size = size;
    hid_report_map = map;
}

static void (*usb_hid_state_ck)(u8 state) = NULL;
static void hid_state_callback(u8 state)
{
    if (usb_hid_state_ck) {
        usb_hid_state_ck(state);
    }
}

void usb_hid_register_state_callback(void *callback)
{
    usb_hid_state_ck = callback;
}

static u32 get_hid_report_desc_len(u32 index)
{
    ASSERT(hid_report_map_size != NULL, "%s\n", "report map err\n");
    return hid_report_map_size;
}
static void *get_hid_report_desc(u32 index)
{
    return hid_report_map;
}

static void (*usb_hid_output_callback)(u8 *buffer, u16 size) = NULL;
void usb_hid_set_output_callback(void *cb)
{
    usb_hid_output_callback = cb;
}

static u8 *hid_ep_in_dma;
static u8 *hid_ep_out_dma;

static u32 hid_tx_data(struct usb_device_t *usb_device, const u8 *buffer, u32 len)
{
    const usb_dev usb_id = usb_device2id(usb_device);
    return usb_g_intr_write(usb_id, HID_EP_IN, buffer, len);
}

static void hid_rx_data(struct usb_device_t *usb_device, u32 ep)
{
    u8 data[MAXP_SIZE_HIDOUT];
    memset(data, 0x00, sizeof(data));
    const usb_dev usb_id = usb_device2id(usb_device);
    u32 rx_len = usb_g_intr_read(usb_id, ep, data, MAXP_SIZE_HIDOUT, 0);

    /* r_printf("%s[len:%d]", __func__, rx_len); */
    /* put_buf(data, rx_len); */
    if (usb_hid_output_callback) {
        usb_hid_output_callback(data, rx_len);
    }
    /* hid_tx_data(usb_device, hid_ep_out_dma, rx_len); */
}

static void hid_endpoint_init(struct usb_device_t *usb_device, u32 itf)
{
    const usb_dev usb_id = usb_device2id(usb_device);
    usb_g_ep_config(usb_id, HID_EP_IN | USB_DIR_IN, USB_ENDPOINT_XFER_INT, 0, hid_ep_in_dma, MAXP_SIZE_HIDIN);

    usb_g_ep_config(usb_id, HID_EP_OUT | USB_DIR_OUT, USB_ENDPOINT_XFER_INT, 1, hid_ep_out_dma, MAXP_SIZE_HIDOUT);
    usb_g_set_intr_hander(usb_id, HID_EP_OUT, hid_rx_data);

    usb_enable_ep(usb_id, HID_EP_IN);

    /* usb_g_set_intr_hander(usb_id, HID_EP_OUT, hid_rx_data); */
    /* usb_g_ep_config(usb_id, HID_EP_OUT, USB_ENDPOINT_XFER_INT, 1, ep_buffer, MAXP_SIZE_HIDOUT); */
}
u32 hid_register(const usb_dev usb_id)
{
    hid_ep_in_dma = usb_alloc_ep_dmabuffer(usb_id, HID_EP_IN | USB_DIR_IN, MAXP_SIZE_HIDIN);
    hid_ep_out_dma = usb_alloc_ep_dmabuffer(usb_id, HID_EP_OUT | USB_DIR_OUT, MAXP_SIZE_HIDOUT);
    /* hid_ep_out_dma = usb_alloc_ep_dmabuffer(usb_id, HID_EP_OUT,MAXP_SIZE_HIDOUT); */
    return 0;
}

void hid_release(const usb_dev usb_id)
{
    return ;
}

static void hid_reset(struct usb_device_t *usb_device, u32 itf)
{
    const usb_dev usb_id = usb_device2id(usb_device);
    log_debug("%s", __func__);
#if USB_ROOT2
    usb_disable_ep(usb_id, HID_EP_IN);
#else
    hid_endpoint_init(usb_device, itf);
#endif
}
static u32 hid_recv_output_report(struct usb_device_t *usb_device, struct usb_ctrlrequest *setup)
{
    const usb_dev usb_id = usb_device2id(usb_device);
    u32 ret = 0;
    u8 read_ep[8];
    u8 mute;
    u16 volume = 0;
    usb_read_ep0(usb_id, read_ep, MIN(sizeof(read_ep), setup->wLength));
    ret = USB_EP0_STAGE_SETUP;
    put_buf(read_ep, 8);


    return ret;
}


static struct usb_device_t *hid_device_hdl = NULL;
static u32 hid_itf_hander(struct usb_device_t *usb_device, struct usb_ctrlrequest *req)
{
    if (req == -1) {
        return 0;
    }
    hid_device_hdl = usb_device;

    const usb_dev usb_id = usb_device2id(usb_device);
    u32 tx_len;
    u8 *tx_payload = usb_get_setup_buffer(usb_device);
    u32 bRequestType = req->bRequestType & USB_TYPE_MASK;
    switch (bRequestType) {
    case USB_TYPE_STANDARD:
        switch (req->bRequest) {
        case USB_REQ_GET_DESCRIPTOR:
            switch (HIBYTE(req->wValue)) {
            case USB_HID_DT_HID:
                tx_payload = (u8 *)sHIDDescriptor + USB_DT_INTERFACE_SIZE;
                tx_len = 9;
                tx_payload = usb_set_data_payload(usb_device, req, tx_payload, tx_len);
                tx_payload[7] = LOBYTE(get_hid_report_desc_len(req->wIndex));
                tx_payload[8] = HIBYTE(get_hid_report_desc_len(req->wIndex));
                break;
            case USB_HID_DT_REPORT:
                hid_endpoint_init(usb_device, req->wIndex);
                tx_len = get_hid_report_desc_len(req->wIndex);
                tx_payload = get_hid_report_desc(req->wIndex);
                usb_set_data_payload(usb_device, req, tx_payload, tx_len);
                hid_state_callback(1);
                break;
            }// USB_REQ_GET_DESCRIPTOR
            break;
        case USB_REQ_SET_DESCRIPTOR:
            usb_set_setup_phase(usb_device, USB_EP0_STAGE_SETUP);
            break;
        case USB_REQ_SET_INTERFACE:
            if (usb_device->bDeviceStates == USB_DEFAULT) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_ADDRESS) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_CONFIGURED) {
                //只有一个interface 没有Alternate
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            }
            break;
        case USB_REQ_GET_INTERFACE:
            if (req->wLength) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_DEFAULT) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_ADDRESS) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_CONFIGURED) {
                tx_len = 1;
                tx_payload[0] = 0x00;
                usb_set_data_payload(usb_device, req, tx_payload, tx_len);
            }
            break;
        case USB_REQ_GET_STATUS:
            if (usb_device->bDeviceStates == USB_DEFAULT) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else if (usb_device->bDeviceStates == USB_ADDRESS) {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            } else {
                usb_set_setup_phase(usb_device, USB_EP0_SET_STALL);
            }
            break;
        }//bRequest @ USB_TYPE_STANDARD
        break;

    case USB_TYPE_CLASS: {
        switch (req->bRequest) {
        case USB_REQ_SET_IDLE:
            usb_set_setup_phase(usb_device, USB_EP0_STAGE_SETUP);
            break;
        case USB_REQ_GET_IDLE:
            tx_len = 1;
            tx_payload[0] = 0;
            usb_set_data_payload(usb_device, req, tx_payload, tx_len);
            break;
        case USB_REQ_SET_REPORT:
            usb_set_setup_recv(usb_device, hid_recv_output_report);
            break;
        }//bRequest @ USB_TYPE_CLASS
    }
    break;
    }
    return 0;
}

u32 hid_desc_config(const usb_dev usb_id, u8 *ptr, u32 *cur_itf_num)
{
    printf("%s--hid interface num:%d\n", __func__, *cur_itf_num);
    u8 *_ptr = ptr;
    memcpy(ptr, sHIDDescriptor, sizeof(sHIDDescriptor));
    ptr[2] = *cur_itf_num;
    if (usb_set_interface_hander(usb_id, *cur_itf_num, hid_itf_hander) != *cur_itf_num) {
        ASSERT(0, "hid set interface_hander fail");
    }

    if (usb_set_reset_hander(usb_id, *cur_itf_num, hid_reset) != *cur_itf_num) {
        ASSERT(0, "hid set interface_reset_hander fail");
    }

    ptr[USB_DT_INTERFACE_SIZE + 7] = LOBYTE(get_hid_report_desc_len(0));
    ptr[USB_DT_INTERFACE_SIZE + 8] = HIBYTE(get_hid_report_desc_len(0));
    *cur_itf_num = *cur_itf_num + 1;
    return sizeof(sHIDDescriptor) ;
}

u32 hid_send_data(const void *p, u32 len)
{
    if (!hid_device_hdl) {
        return 0;
    }
    return hid_tx_data(hid_device_hdl, p, len);
}

/* ======================================================================== */
/*  Makropad-Teil                                                           */
/* ======================================================================== */
#include "usb/device/custom_hid.h"
#include "macropad.h"

/* Report-Deskriptor der Tastatur-Schnittstelle (eigene Fassung nach HID-Spezifikation; nur die Berichtsformate
 * sind festgelegt): Report 1 Tastatur (Modifier, reserviert, 6 Tasten; 5 LED-Bits aus), Report 2 Maus
 * (3 Tasten, X, Y, Rad), Report 5 Medien (ein 16-Bit-Consumer-Code). */
#define HI(t, v)        (t), (v)
static const u8 mp_kb_report_map[] = {
    /* Tastatur */
    HI(0x05, 0x01), HI(0x09, 0x06), HI(0xa1, 0x01), HI(0x85, 0x01),
    HI(0x05, 0x07), HI(0x15, 0x00), HI(0x25, 0x01), HI(0x75, 0x01), HI(0x95, 0x08),
    HI(0x19, 0xe0), HI(0x29, 0xe7), HI(0x81, 0x02),                    /* 8 Modifier-Bits */
    HI(0x75, 0x08), HI(0x95, 0x01), HI(0x81, 0x03),                    /* reserviertes Byte */
    HI(0x05, 0x08), HI(0x75, 0x01), HI(0x95, 0x05),
    HI(0x19, 0x01), HI(0x29, 0x05), HI(0x91, 0x02),                    /* LEDs Num..Kana */
    HI(0x75, 0x03), HI(0x95, 0x01), HI(0x91, 0x03),                    /* Auffuellen */
    HI(0x05, 0x07), HI(0x75, 0x08), HI(0x95, 0x06), HI(0x15, 0x00), 0x26, 0xff, 0x00,
    HI(0x19, 0x00), 0x2a, 0xff, 0x00, HI(0x81, 0x00),                  /* 6 Tastencodes */
    0xc0,
    /* Maus */
    HI(0x05, 0x01), HI(0x09, 0x02), HI(0xa1, 0x01), HI(0x85, 0x02), HI(0x09, 0x01), HI(0xa1, 0x00),
    HI(0x05, 0x09), HI(0x15, 0x00), HI(0x25, 0x01), HI(0x75, 0x01), HI(0x95, 0x03),
    HI(0x19, 0x01), HI(0x29, 0x03), HI(0x81, 0x02),                    /* 3 Tasten */
    HI(0x75, 0x05), HI(0x95, 0x01), HI(0x81, 0x03),                    /* Auffuellen */
    HI(0x05, 0x01), HI(0x15, 0x81), HI(0x25, 0x7f), HI(0x75, 0x08), HI(0x95, 0x03),
    HI(0x09, 0x30), HI(0x09, 0x31), HI(0x09, 0x38), HI(0x81, 0x06),    /* X, Y, Rad relativ */
    0xc0, 0xc0,
    /* Medien */
    HI(0x05, 0x0c), HI(0x09, 0x01), HI(0xa1, 0x01), HI(0x85, 0x05),
    HI(0x15, 0x00), 0x26, 0xff, 0x03, HI(0x75, 0x10), HI(0x95, 0x01),
    HI(0x19, 0x00), 0x2a, 0xff, 0x03, HI(0x81, 0x00),
    0xc0,
};

/* Konfigurationskanal: 65 Byte (Report-ID + 64) kommen als 64 + 1 Byte an. */
static u8 mp_rx_buf[65];
static u8 mp_rx_len;

static void mp_custom_hid_rx(void *priv, u8 *buf, u32 len)
{
    if (mp_rx_len == 0 && (len == 0 || buf[0] != 0x03)) {
        return;                         /* kein Anfang eines Report-3-Pakets */
    }
    if (mp_rx_len + len > sizeof(mp_rx_buf)) {
        len = sizeof(mp_rx_buf) - mp_rx_len;
    }
    memcpy(mp_rx_buf + mp_rx_len, buf, len);
    mp_rx_len += len;
    if (mp_rx_len >= sizeof(mp_rx_buf)) {
        mp_rx_len = 0;
        mp_config_rx(mp_rx_buf);
    }
}

void mp_usb_init(void)
{
    usb_hid_set_repport_map(mp_kb_report_map, sizeof(mp_kb_report_map));
    usb_start();
    custom_hid_set_rx_hook(NULL, mp_custom_hid_rx);
}

int mp_usb_send_keyboard(const u8 *report8)
{
    u8 pkt[9];
    pkt[0] = 1;
    memcpy(pkt + 1, report8, 8);
    return hid_send_data(pkt, sizeof(pkt));
}

int mp_usb_send_mouse(const u8 *report4)
{
    u8 pkt[5];
    pkt[0] = 2;
    memcpy(pkt + 1, report4, 4);
    return hid_send_data(pkt, sizeof(pkt));
}

int mp_usb_send_media(u16 usage)
{
    u8 pkt[3] = {5, usage & 0xff, usage >> 8};
    return hid_send_data(pkt, sizeof(pkt));
}

int mp_usb_send_config(const u8 *report65)
{
    /* Endpunkt fasst 64 Byte: in zwei Paketen senden (64 + 1). Am Geraet pruefen! */
    if (!custom_hid_get_ready(0)) {
        return 0;
    }
    custom_hid_tx_data(0, report65, 64);
    return custom_hid_tx_data(0, report65 + 64, 1);
}
#endif
