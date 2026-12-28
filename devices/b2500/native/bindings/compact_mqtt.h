/* HMA-1 local MQTT memory map. Use only with the matching stock fingerprint.
 * READ registers are observed by the foreground task. Writes are limited to
 * report scratch space and the stock transmitter's busy flag and timer. */
#pragma once
#include <stdint.h>
#define BYTE(a) (*(volatile uint8_t *)(a))
#define HALF(a) (*(volatile uint16_t *)(a))

/* discovery */
#define RAW ((char *)0x2000dfa1)
#define AT ((char *)0x2000e3a1)
#define ID ((const char *)0x2000d81a)
/* Last nine bytes of the report buffer. Cleared on MQTT setup. */
#define LAST HALF(0x2000e398)
#define SLOT BYTE(0x2000e39a)
#define RADIO_READY BYTE(0x20007c82)
#define RADIO_STATE BYTE(0x20007c84)
#define TX_BUSY BYTE(0x20007c90)
#define MQTT_STATE BYTE(0x20007d21)
#define CLOCK_STATE BYTE(0x20007d28)
#define RADIO_PENDING BYTE(0x20007d38)
#define AT_PENDING BYTE(0x20007cf7)
#define DISPATCH_STATE BYTE(0x20007d97)
#define TICK_MS HALF(0x20007872)
#define SLOT_PERIOD HALF(0x0802f4fc)
#define METER_STATE BYTE(0x20007d72)
#define AT_TIMER HALF(0x20007db0)
#define METER_TIMER HALF(0x20007dba)
#define METER_START HALF(0x20007d86)
#define TX_START HALF(0x20007c92)
#define SUBSCRIBED_ID ((volatile const uint8_t *)0x2000dd29)

/* Balance forecast and immutable recipe settings. */
#define CACHE ((volatile const uint8_t *)0x200089b4)
#define PACK  ((volatile const uint8_t *)0x2000abe3)
#define ALERT (*(volatile const uint16_t *)0x0802eb52)
#define SETTINGS ((volatile const uint16_t *)0x0802ed74)
