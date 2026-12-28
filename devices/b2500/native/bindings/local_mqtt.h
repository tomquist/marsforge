/* HMA-1 local MQTT memory map. Use only with the matching stock fingerprint.
 * READ registers are observed by the foreground task. Writes are limited to
 * report scratch space and the stock transmitter's busy flag and timer. */
#pragma once
#include <stdint.h>
#define BYTE(a) (*(volatile uint8_t *)(a))
#define HALF(a) (*(volatile uint16_t *)(a))

/* discovery */
#define RAW ((char *)0x2000dfad)
#define AT ((char *)0x2000e3ad)
#define ID ((const char *)0x2000d826)
/* Last nine bytes of the report buffer. Cleared on MQTT setup. */
#define LAST HALF(0x2000e3a4)
#define SLOT BYTE(0x2000e3a6)
#define SETTINGS ((volatile const uint16_t *)0x0802f020)
#define RADIO_READY BYTE(0x20007c8e)
#define RADIO_STATE BYTE(0x20007c90)
#define TX_BUSY BYTE(0x20007c9c)
#define MQTT_STATE BYTE(0x20007d2d)
#define CLOCK_STATE BYTE(0x20007d34)
#define RADIO_PENDING BYTE(0x20007d44)
#define AT_PENDING BYTE(0x20007d03)
#define DISPATCH_STATE BYTE(0x20007da3)
#define TICK_MS HALF(0x20007872)
#define SLOT_PERIOD HALF(0x0802f7a8)
#define METER_STATE BYTE(0x20007d7e)
#define AT_TIMER HALF(0x20007dbc)
#define METER_TIMER HALF(0x20007dc6)
#define METER_START HALF(0x20007d92)
#define TX_START HALF(0x20007c9e)
#define SUBSCRIBED_ID ((volatile const uint8_t *)0x2000dd35)

/* balance forecast */
#define CACHE ((volatile const uint8_t *)0x200089c0) /* SCONF1..TR */
#define PACK  ((volatile const uint8_t *)0x2000abef) /* main battery */
#define ALERT (*(volatile const uint16_t *)0x0802edfe)

/* policy */
#define SESSION (*(volatile uint32_t *)0x2000e3a8)
#define DEFAULTS (*(volatile const uint32_t *)0x0802f020)
#define SIZE (*(volatile const uint16_t *)0x20007d20)
