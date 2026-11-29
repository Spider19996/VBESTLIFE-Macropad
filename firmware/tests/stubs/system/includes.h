#pragma once
#include "typedef.h"
int syscfg_read(u16 id, void *buf, u16 len);
int syscfg_write(u16 id, const void *buf, u16 len);
int usr_timer_add(void *priv, void (*func)(void *), u32 ms, u8 priority);
struct fake_port { u32 IN; };
struct fake_usb { u32 CON0; };
extern struct fake_port fake_porta, fake_portb;
extern struct fake_usb fake_usb1;
#define JL_PORTA (&fake_porta)
#define JL_PORTB (&fake_portb)
#define JL_USB1 (&fake_usb1)
