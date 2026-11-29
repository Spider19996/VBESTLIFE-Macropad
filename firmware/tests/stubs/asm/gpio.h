#pragma once
#include "typedef.h"
enum { IO_PORTA_00, IO_PORTA_01, IO_PORTA_02, IO_PORTA_03, IO_PORTA_04, IO_PORTA_07, IO_PORTB_00, IO_PORTB_01,
       IO_PORTB_02, IO_PORTB_03, IO_PORTB_04, IO_PORTB_05, IO_PORTB_06, IO_PORTB_07, IO_PORTB_08, IO_PORTB_09, IO_PORT_DP1,
       IO_PORT_DM1, IO_COUNT };
void gpio_set_die(u32 pin, u32 on);
void gpio_set_direction(u32 pin, u32 in);
void gpio_set_pull_up(u32 pin, u32 on);
void gpio_set_pull_down(u32 pin, u32 on);
void gpio_direction_output(u32 pin, u32 value);
void gpio_set_output_value(u32 pin, u32 value);
int gpio_read(u32 pin);
int gpio_set_hd(u32 pin, int on);
u32 gpio_set_hd0(u32 pin, u32 on);
void usb1_iomode(int gpio);
