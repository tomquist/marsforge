/* HMA-1 foreground policy. All switch writes go through the original drivers.
 * The only relaxed predicate is full charge in the direct PV sequence. */
#include <stdint.h>
#ifdef COMPACT
#define DELTA 12
#define PV_SWITCH 0x08029e25
#define OUTPUT_SWITCH 0x08016c9d
#define DIRECT_SWITCH 0x08029ea5
#define FULL 0x0802af61
#else
#define DELTA 0
#define PV_SWITCH 0x0802a231
#define OUTPUT_SWITCH 0x08016ee9
#define DIRECT_SWITCH 0x0802a2b1
#define FULL 0x0802b20d
#endif
#define RAM(a) ((volatile uint8_t *)((a)-DELTA))
#define CFG RAM(0x20008aa3)
#define PACK RAM(0x2000abef)
#define SIZE (*(volatile uint16_t *)RAM(0x20007d20))
#define SWITCH(addr) ((void (*)(unsigned,unsigned))(addr))
#define CHARGE 1
#define DISCHARGE 2
#define DIRECT 4

struct policy {
    uint8_t blocked, mode, inhibit, low, high, latched, request;
};
#define S (*(volatile struct policy *)0x20014000)
extern const volatile struct policy defaults;
extern int previous_number(const char *);

void initialize(void *ptr, unsigned n) {
    S = defaults;
    ((void (*)(void *,unsigned))0x08007acf)(ptr,n);
}

/* Exact complete replacement, cd=91,p=RCDLLHH. 00 means no extra limit.
 * Commands are parsed by the foreground task, never from an interrupt. */
int command(const char *p) {
    if (p[0]!='9' || p[1]!='1') return previous_number(p);
    if (SIZE!=15 || p[2]!=',' || p[3]!='p' || p[4]!='=' ||
        p[12]!='"' || p[13]!='\r' || p[14]!='\n' || p[15]) return 91;
    unsigned char digits[7];
    for (unsigned i=0;i<7;i++) {
        unsigned digit=p[5+i]-'0';
        if (digit>9) return 91;
        digits[i]=digit;
    }
    unsigned low=10*digits[3]+digits[4], high=10*digits[5]+digits[6];
    if (digits[0]>2 || digits[1]>1 || digits[2]>1 ||
        low+2>(high ? high : 100)) return 91;
    S.mode=digits[0];
    S.inhibit=digits[1]+2*digits[2];
    S.low=low;
    S.high=high;
    return 91;
}

/* Called just before stock power-state dispatch. The charge estimate belongs
 * to the main pack. The full-charge sequence has its own pack selector. */
unsigned dispatch(void) {
    unsigned soc=PACK[83] | (PACK[84]<<8);
    unsigned high=S.high, low=S.low, latch=S.latched, old=S.blocked;
    if (soc<=100) {
        if (!high || soc+2<=high) latch &= ~CHARGE;
        else if (soc>=high) latch |= CHARGE;
        if (!low || soc>=low+2) latch &= ~DISCHARGE;
        else if (soc<=low) latch |= DISCHARGE;
    } else {
        latch=(high ? CHARGE : 0) | (low ? DISCHARGE : 0);
    }
    S.latched=latch;
    unsigned mask=latch | S.inhibit;
    unsigned state=CFG[12];
    unsigned request=S.mode==2 && !CFG[110] && !CFG[128] && soc<=100;
    if (S.mode==1 || (S.mode==2 && !request)) mask |= DIRECT;
    /* Drop a manual route via stock shutdown when its owner releases it.
     * Full-charge auto routing may subsequently qualify again. */
    if (S.request && !request && state>=1 && state<=3) {
        SWITCH(DIRECT_SWITCH)(0,0);
        SWITCH(DIRECT_SWITCH)(1,0);
        CFG[12]=state=0;
    }
    S.request=request;
    S.blocked=mask;
    for (unsigned k=0;k<2;k++) {
        if ((mask & CHARGE) && (CFG[17] & (4<<k))) SWITCH(PV_SWITCH)(k,0);
        if ((mask & DISCHARGE) && (CFG[17] & (1<<k))) SWITCH(OUTPUT_SWITCH)(k,0);
        if ((mask & DIRECT) && (CFG[17] & (16<<k))) SWITCH(DIRECT_SWITCH)(k,0);
        /* Re-enter the stock start states on release. Never force an enable. */
        if ((old & ~mask) & CHARGE) RAM(0x2000d43b)[72*k]=0;
        if ((old & ~mask) & DISCHARGE) RAM(0x2000d3cb)[56*k]=0;
    }
    return state;
}

unsigned qualify(void) {
    unsigned full=((unsigned (*)(void))FULL)();
    return S.mode ? S.request : full;
}

unsigned retain(const uint8_t *selected) {
    return S.mode ? (S.request ? 100 : 0) : (selected[83] | (selected[84]<<8));
}
