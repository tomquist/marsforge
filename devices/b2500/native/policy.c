/* V232.2 MQTT command extension. The stock parser already checked the
 * topic and payload length. Preserve ordinary commands via stock atoi. */
#include <stdint.h>
#define CODE __attribute__((section(".policy_code")))
#define SESSION (*(volatile uint32_t *)0x2000e3a8)
#define DEFAULTS (*(volatile const uint32_t *)0x0802f020)
#define SIZE (*(volatile const uint16_t *)0x20007d20)
extern int stock_number(const char *);

/* Return target and deadband in the same halfword order as recipe flash.
 * The MQTT session word stores a tagged pair and its one's complement. */
__attribute__((section(".policy_read"))) unsigned policy_read(void) {
    unsigned word = SESSION, pair = word & 65535;
    if ((word >> 16) != (pair ^ 65535) || (pair & 0xf000) != 0xa000 ||
        (pair & 255) > 100) return DEFAULTS;
    return (pair & 255) | ((pair & 0xf00) << 8);
}

CODE int policy_command(const char *p) {
    if (p[0] != '9' || p[1] != '0') return stock_number(p);
    /* cd=90,i=0..100 or cd=90,d=0..15. No signs, padding or suffix. */
    unsigned n = SIZE;
    if (n < 9 || n > 11 || p[2] != ',' || p[4] != '=' ||
        (p[3] != 'i' && p[3] != 'd') || (p[5] == '0' && n != 9)) return 90;
    unsigned value = 0;
    for (unsigned j = 5; j < n-3; ++j) {
        unsigned digit = p[j] - '0';
        if (digit > 9) return 90;
        value = value * 10 + digit;
    }
    if (p[n-3] != '"' || p[n-2] != '\r' || p[n-1] != '\n' || p[n]) return 90;
    unsigned old = policy_read(), target = old & 65535, deadband = old >> 16;
    if (p[3] == 'i') target = value;
    else deadband = value;
    if (target <= 100 && deadband <= 15) {
        unsigned pair = 0xa000 | (deadband << 8) | target;
        SESSION = pair | ((pair ^ 65535) << 16);
    }
    return 90; /* unused stock dispatch number */
}
