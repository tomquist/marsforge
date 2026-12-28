/* HMA-1 V232.2. Read-only forecast from the MCU's own SH367309 cache
 * and the exact cell report. No new I2C transactions or AFE writes. */
#include <stdint.h>

extern int cells(char *), format(char *, const char *, ...);
extern unsigned length(const char *);
#define CACHE ((volatile const uint8_t *)0x200089c0) /* SCONF1..TR */
#define PACK  ((volatile const uint8_t *)0x2000abef) /* main battery */
#define ALERT (*(volatile const uint16_t *)0x0802edfe)
#define SECTION(name) __attribute__((section(".balance_forecast." #name)))

#ifdef DETAIL
static const char suffix[] SECTION(data) = ",%d,%d,%d,%d,%d,%d,%d,%d]";
#else
static const char suffix[] SECTION(data) = ",%d,%d,%d,%d]";

#endif

int SECTION(entry) forecast_cells(char *raw) {
    cells(raw);
    unsigned n = length(raw);
    /* Preserve the shorter, valid stock JSON on a failed register read,
     * missing pack, unreliable EEPROM cache, or invalid configuration. */
    unsigned cfg = CACHE[0], threshold = CACHE[8] * 20;
    if (n < 104 || n > 384 || raw[n-1] != ']' || (PACK[1] & 0x80) ||
            (cfg & 15) != 14 || !threshold) return n;
    unsigned lo = 65535, hi = 0, predicted = 0, host = 0;
    const char *p = raw + 3; /* [13 */
    for (unsigned field = 1; field <= 50; ++field) {
        if (*p++ != ',' || *p < '0' || *p > '9') return n;
        unsigned v = 0;
        do {
            v = v * 10 + *p++ - '0';
            if (v > 65535) return n;
        } while (*p >= '0' && *p <= '9');
        if (field <= 14) {
            if (!v || v > 5120) return n;
            if (v < lo) lo = v;
            if (v > hi) hi = v;
            if (v > threshold) predicted |= 1u << (field - 1);
        } else if (field == 49) host = v;
    }
    if (p != raw + n - 1) return n;
    unsigned manual = (cfg >> 4) & 1;
    if (manual) predicted = host & 0x3fff;
#ifdef DETAIL
    unsigned thermal = PACK[0x4e] & 15;
    if (thermal) predicted = 0;
    unsigned count = 0;
    for (unsigned bits = predicted; bits; bits &= bits - 1) ++count;
    format(raw + n - 1, suffix, manual, threshold, predicted, hi - lo >= ALERT,
           thermal, lo, hi, count);
#else
    if (PACK[0x4e] & 0x0f) predicted = 0; /* BSTATUS2 temperature interlocks */
    format(raw + n - 1, suffix, manual, threshold, predicted, hi - lo >= ALERT);
#endif
    return length(raw);
}
