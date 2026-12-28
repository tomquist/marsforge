// Pinned FC41D service firmware. The original foreground scheduler owns task().
#include <stdint.h>
#include "plan.h"

#define UART ((volatile uint32_t *)0x40013800)
#define NOW (*(volatile uint16_t *)0x20007872)
#define S (*(struct state *)RAM)
#define BLOCK 1536
#define MAGIC 0x3246514d
enum { START, VERSION, INIT, NAME, SERVICE, WRITE_CHAR, NOTIFY_CHAR, ERASE,
       ADVERTISE, RECEIVE, PROMPT, WRITE, ACK, DONE, COMPLETE, FAILED };

struct state {
    volatile uint32_t magic, offset;
    // The transfer buffer is idle during stock radio registration.
    union { volatile uint16_t rx, registration_held; };
    volatile uint16_t tx;
    volatile uint16_t since;
    volatile uint8_t phase;
    const uint8_t *volatile cursor;
    uint8_t expected[32], command[64], response[128], frame[BLOCK+44+72];
};
_Static_assert(sizeof(struct state)<=2044, "radio scratch overflow");
static const uint8_t root[32] = ROOT;

#ifdef ON_DEMAND
#define EXTRA __attribute__((section(".extra"),noinline))
#define POWER ((volatile uint32_t *)0x40011000) // PC15
#define RADIO_STATE (*(volatile uint8_t *)RADIO_RAM)
#define BOOT_STATE (*(volatile uint8_t *)(RADIO_RAM-1))
#define CALL(addr) ((void (*)(void))(addr))()
enum { NORMAL, REQUESTED, OFF, RUN, DRAIN };
struct service {
    volatile uint8_t mode, matched;
    volatile uint16_t at;
};
#define G (*(struct service *)(RAM+2044))

static inline __attribute__((always_inline)) void reset_service(void) {
#if REGISTRATION_PAUSE_MS
    S.registration_held=0;
#endif
    S.since=0;
    S.magic=0;
}

// Clear retained RAM on every MCU reset, then tail-call the original SystemInit.
void startup(void) {
    G.mode=NORMAL;
    G.matched=0;
    reset_service();
#ifdef INTEGRATED
    web_startup();
#else
    CALL(SYSTEM_INIT);
#endif
}

// Preserve the stock receive path, including every unmatched byte.
// The trigger is printable ASCII and contains no stock frame start byte.
void observe(unsigned byte) {
#ifdef INTEGRATED
    if (RADIO_STATE<3) { stock_byte(byte); return; }
    web_observe(byte);
    if (RADIO_STATE!=3) { G.matched=0; return; }
#else
    ((void (*)(unsigned))STOCK_BYTE)(byte);
#endif
    unsigned n=G.matched;
    if (n && (uint16_t)(NOW-G.at)>2000) n=0;
    if (RADIO_STATE==3 && G.mode==NORMAL && byte==TRIGGER[n]) {
        G.at=NOW;
        if (++n==sizeof(TRIGGER)-1) {
            G.mode=REQUESTED;
            n=0;
        }
    } else n=0;
    G.matched=n;
}
#else
#define EXTRA
#endif

void irq(void) {
#ifdef ON_DEMAND
    if (G.mode<=REQUESTED) {
#ifdef INTEGRATED
        if (RADIO_STATE<3) { stock_irq(); return; }
        web_irq();
#else
        CALL(STOCK_IRQ);
#endif
        return;
    }
#endif
    unsigned status = UART[0];
    if (status & 63) {
        uint8_t c = UART[1];
        if ((status & 32) && S.magic == MAGIC) {
            unsigned n = S.rx;
            if (S.phase == RECEIVE && n < 4 && c != "MFQ2"[n])
                S.rx = c == 'M';
            else if (S.phase != RECEIVE) {
                if (n < sizeof S.response) {
                    S.response[n]=c;
                    S.rx=n+1;
                    // BLE can deliver the next write before the next task pass.
                    // Switch buffers at the exact end of the notification reply.
                    if (S.phase==ACK && S.offset<TOTAL && n==3 &&
                        S.response[0]=='O' && S.response[1]=='K' &&
                        S.response[2]=='\r' && c=='\n') {
                        S.rx=0;
                        S.since=NOW;
                        S.phase=RECEIVE;
                    }
                }
            } else if (n < BLOCK+44) {
                S.frame[n] = c;
                S.rx = n+1;
            }
        }
    }
    if ((status & 128) && (UART[3] & 128)) {
        if (S.magic == MAGIC && S.tx) {
            UART[1] = *S.cursor++;
            S.tx--;
        }
        if (!S.tx) UART[3] &= ~128u;
    }
}

static void transmit(unsigned phase, const void *data, unsigned count) {
    S.rx = 0;
    S.phase = phase;
    S.since = NOW;
    S.cursor = data;
    S.tx = count;
    __asm volatile("dmb" ::: "memory");
    UART[3] |= 128;
}

static unsigned length(const char *p) {
    unsigned i=0;
    while (p[i]) i++;
    return i;
}

static void line(unsigned phase, const char *p) {
    transmit(phase,p,length(p));
}

static int ends(const char *p) {
    unsigned n=S.rx, l=length(p);
    if (n<l) return 0;
    for (unsigned i=0;i<l;i++) if (S.response[n-l+i]!=p[i]) return 0;
    return 1;
}

// FIPS 180-4 SHA-256 over one complete wire frame, padded in place.
static const uint32_t k[64]={
0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2};
#define R(x,n) ((x>>n)|(x<<(32-n)))
static EXTRA int valid(unsigned size) {
    uint32_t h[8]={0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,
                   0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19};
    uint8_t *p=S.frame;
    unsigned end=(size+72)&~63u;
    p[size]=128;
    for (unsigned i=size+1;i<end;i++) p[i]=0;
    p[end-2]=size>>5;
    p[end-1]=size<<3;
    for (unsigned j=0;j<end;j+=64) {
        uint32_t w[16],a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],z=h[7];
        for (unsigned i=0;i<64;i++) {
            unsigned m=i&15;
            if (i<16) {
                uint8_t *q=p+j+4*i;
                w[m]=((uint32_t)q[0]<<24)|(q[1]<<16)|(q[2]<<8)|q[3];
            } else {
                uint32_t x=w[(i+1)&15],y=w[(i+14)&15];
                w[m]+=(R(x,7)^R(x,18)^(x>>3))+w[(i+9)&15]+(R(y,17)^R(y,19)^(y>>10));
            }
            uint32_t t=z+(R(e,6)^R(e,11)^R(e,25))+((e&f)^(~e&g))+k[i]+w[m];
            uint32_t next=t+(R(a,2)^R(a,13)^R(a,22))+((a&b)^(a&c)^(b&c));
            z=g; g=f; f=e; e=d+t; d=c; c=b; b=a; a=next;
        }
        h[0]+=a; h[1]+=b; h[2]+=c; h[3]+=d;
        h[4]+=e; h[5]+=f; h[6]+=g; h[7]+=z;
    }
    for (unsigned i=0;i<32;i++)
        if ((uint8_t)(h[i/4]>>(24-8*(i%4)))!=S.expected[i]) return 0;
    return 1;
}

static uint8_t *prefix(const char *p) {
    uint8_t *q=S.command;
    while (*p) *q++=*p++;
    return q;
}

static void submit(unsigned phase,uint8_t *q) {
    *q++='\r'; *q++='\n';
    transmit(phase,S.command,q-S.command);
}

static const char *const setup[]={
    [VERSION]="AT+QVERSION\r\n",
    [INIT]="AT+QBLEINIT=2\r\n",
    [NAME]="AT+QBLENAME=MF_B2500\r\n",
    [SERVICE]="AT+QBLEGATTSSRV=ff00\r\n",
    [WRITE_CHAR]="AT+QBLEGATTSCHAR=ff01\r\n",
    [NOTIFY_CHAR]="AT+QBLEGATTSCHAR=ff02\r\n",
    [ERASE]="AT+QFOTA=\"ota/init\"\r\n",
    [ADVERTISE]="AT+QBLEADVSTART\r\n"
};

void task(void) {
    if (S.magic!=MAGIC) {
        S.phase=START;
        S.offset=S.tx=S.rx=0;
        S.since=NOW;
        for (unsigned i=0;i<32;i++) S.expected[i]=root[i];
        S.magic=MAGIC;
        return;
    }
    unsigned phase=S.phase, elapsed=(uint16_t)(NOW-S.since);
    if (phase>=COMPLETE) return;
    if (elapsed>45000) { S.phase=FAILED; return; }
    if (S.tx || (phase==ACK && S.offset<TOTAL)) return;
    unsigned n=TOTAL-S.offset;
    if (n>BLOCK) n=BLOCK;
    if (phase==START) {
        if (elapsed>=1200) line(VERSION,setup[VERSION]);
    } else if (phase==RECEIVE) {
        if (S.rx<n+44) return;
        if (S.rx!=n+44 || !valid(n+44)) { S.phase=FAILED; return; }
        for (unsigned i=0;i<32;i++) S.expected[i]=S.frame[12+n+i];
        uint8_t *q=prefix("AT+QFOTA=\"ota/write\",");
        for (unsigned div=1000;div;div/=10)
            if (n>=div) *q++='0'+(n/div)%10;
        submit(PROMPT,q);
    } else if (phase==PROMPT) {
        if (ends(">\r\n")) transmit(WRITE,S.frame+12,n);
#ifdef ON_DEMAND
    } else if (phase==DONE && ends("OK\r\n+QFOTASTA:reboot\r\n")) {
        // Both replies may arrive between foreground passes. The module
        // has accepted submission. Keep the drain delay before cycling power.
        S.phase=COMPLETE;
#endif
    } else if (ends("OK\r\n")) {
        if (phase==VERSION && !ends("+QVERSION:" RADIO_VERSION "\r\nOK\r\n"))
            S.phase=FAILED;
        else if (phase<ADVERTISE) line(phase+1,setup[phase+1]);
        else if (phase==WRITE) {
            S.offset+=n;
            uint8_t *q=prefix("AT+QBLEGATTSNTFY=ff02,8,4d465132");
            const char *hex="0123456789abcdef";
            for (unsigned i=0;i<4;i++) {
                uint8_t b=S.offset>>(8*i);
                *q++=hex[b>>4]; *q++=hex[b&15];
            }
            submit(ACK,q);
        } else if (phase==DONE) S.phase=COMPLETE;
        else if (S.offset==TOTAL) line(DONE,"AT+QFOTA=\"ota/done\"\r\n");
        else { S.rx=0; S.since=NOW; S.phase=RECEIVE; }
    }
}

// Each stock caller stores our return value back to its own state byte.
// Leave the save pending during a short AT reply, or during maintenance
// reception. The next foreground pass retries without masking interrupts.
// V230.7 needs the extra flash slot for this routine.
#define CHARGE_SAVE 4
#define OUTPUT_SAVE 3
#define AT_REPLY_MS 100
#define AT_RETRY_MS 500
#if REGISTRATION_PAUSE_MS
EXTRA
#endif
unsigned account(unsigned pending) {
#ifdef INTEGRATED
    if (G.mode==NORMAL) return web_account(pending);
#endif
#ifdef ON_DEMAND
    uint16_t at=AT_TIMER;
    if (G.mode==NORMAL && at && (uint16_t)(NOW-at)<AT_REPLY_MS) {
#if REGISTRATION_PAUSE_MS
        // V230.7 can queue both discharge and output saves in the same
        // pass as QSTAST. Reserve one retry interval from command start
        // while RX interrupts keep collecting the reply. Backdate the
        // shared timer so dispatch uses the same wrap-safe elapsed check.
        if (pending==OUTPUT_SAVE && ACCOUNT[10]==OUTPUT_SAVE && ACCOUNT[20]==OUTPUT_SAVE)
            S.since=at-(REGISTRATION_PAUSE_MS-AT_RETRY_MS);
#endif
        return pending;
    }
#endif
    if (S.magic==MAGIC && S.phase>=VERSION && S.phase<COMPLETE &&
        !(S.phase==WRITE && S.tx>600)) return pending;
#if REGISTRATION_PAUSE_MS
    // Give GATT setup one quiet accounting cycle on V230.7. Repeated
    // charge saves must not keep restarting this pause.
    if (G.mode==NORMAL && !at && !S.registration_held && RADIO_STATE==2 && pending==CHARGE_SAVE) {
        S.registration_held=1;
        S.since=NOW;
    }
#endif
    ((void (*)(void))SAVE)();
    return 0;
}


#ifdef ON_DEMAND
// Replace only the foreground radio task during the maintenance window.
// Cycle the module alone. Leave the MCU scheduler and protection loops live.
void dispatch(void) {
    unsigned mode=G.mode;
    unsigned age=(uint16_t)(NOW-G.at);
    if (mode==NORMAL) {
#ifdef INTEGRATED
        web_dispatch();
#else
        // Stock runs radio before accounting. Give an imminent charge
        // save this pass unless an outstanding command needs servicing.
        if (!AT_TIMER && ACCOUNT[0]==CHARGE_SAVE) return;
#if REGISTRATION_PAUSE_MS
        if (RADIO_STATE!=2) S.registration_held=0;
        if (S.since) {
            if ((uint16_t)(NOW-S.since)<REGISTRATION_PAUSE_MS) return;
            S.since=0;
        }
#endif
        CALL(STOCK_TASK);
#endif
    } else if (mode==REQUESTED) {
        if (age<150) return;
        UART[3]&=~128u;
        POWER[5]=1u<<15;
        reset_service();
        G.at=NOW;
        G.mode=OFF;
    } else if (mode==OFF) {
        if (age<5000) return;
        POWER[4]=1u<<15;
        G.mode=RUN;
        task();
    } else if (mode==RUN) {
        task();
        if (S.phase>=COMPLETE) {
            G.at=NOW;
            G.mode=DRAIN;
        }
    } else if (age>=10000) {
        UART[3]&=~128u;
        POWER[5]=1u<<15;
        reset_service();
        BOOT_STATE=0;
        RADIO_STATE=0;
        G.mode=NORMAL;
    }
}
#endif
