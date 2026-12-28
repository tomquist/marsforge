// FC41D socket 3 in buffered mode.
#include <stdint.h>
#include "web.h"
#ifndef INTEGRATED
#define FIELD_SEPARATOR '='
#else
#define FIELD_SEPARATOR ','
#endif
#ifndef PACKET_SIZE
#define PACKET_SIZE 2200
#endif
extern void system_init(void), stock_task(void), stock_irq(void), stock_byte(unsigned);
extern int format(char *, const char *, ...), runtime(char *), cells(char *), electrical(char *);
extern unsigned length(const char *);
#define UART ((volatile uint32_t *)0x40013800)
#define S (*(struct web *)0x20012000)
enum { IDLE, OPEN, READ, HEX, SEND, RESTORE, CLOSE };
struct web {
    volatile uint16_t rx, tx, pending, arrived, ready;
    volatile uint8_t phase;
    uint8_t listening, client, used;
    uint16_t since, last, offset, total;
    const char *volatile cursor;
#ifdef INTEGRATED
    uint16_t subscribed;
    volatile uint32_t check[CHECK_COUNT];
    uint16_t changed;
    uint8_t outputs;
#endif
    uint16_t quiet, held;
#if REGISTRATION_PAUSE_MS
    uint16_t online;
#endif
#ifdef INTEGRATED
    char line[128];
#else
    char line[64];
#endif
    char reply[1600], packet[PACKET_SIZE], cmd[3000], raw[1536];
};
_Static_assert(sizeof(struct web) <= 0x2200 + PACKET_SIZE - 2200, "web SRAM overflow");

// Clear all state consulted before the first transaction, including warm starts.
void startup(void) {
#if REGISTRATION_PAUSE_MS
    S.quiet=S.held=S.online=0;
#else
    S.quiet=S.held=0;
#endif
    S.phase=S.used=S.listening=S.pending=S.ready=S.last=0;
#ifdef INTEGRATED
    S.subscribed=S.changed=S.outputs=0;
    for (unsigned i=0;i<CHECK_COUNT;i++) S.check[i]=0;
#endif
    system_init();
}
static int starts(const char *p,const char *prefix) {
    while (*prefix) if (*p++!=*prefix++) return 0;
    return 1;
}
#ifdef INTEGRATED
#include "mqtt_check.h"
#endif
// QIRD bodies are handled exclusively by irq(). Only accept children of listener 3.
__attribute__((section(".tail"))) void observe(unsigned byte) {
    stock_byte(byte);
    // V230.7 has a tight GATT registration window. Avoid per-byte
    // parsing until its listener is active. V232.2 can track lines
    // continuously and only looks for recv after an incoming event.
#if REGISTRATION_PAUSE_MS
    if (!S.listening) return;
#endif
    unsigned n=S.used;
    if (byte!='\n') {
        if (n<sizeof S.line-1) S.line[S.used++]=byte;
        return;
    }
    S.used=0;
    S.line[n]=0;
#ifdef INTEGRATED
    if (n>80 && n<sizeof S.line-1) remember(S.line,n);
#endif
    int incoming=starts(S.line,"+QIURC: \"incoming\",");
    if (incoming || ((REGISTRATION_PAUSE_MS || S.pending) && starts(S.line,"+QIURC: \"recv\","))) {
        char *p=S.line+(incoming?19:15);
        unsigned id=*p++-'0';
        if (*p>='0' && *p<='9') id=id*10+*p++-'0';
        if (id<4 || id>11) return;
        if (incoming && starts(p,",3,")) {
            S.ready&=~(1u<<id);
            if (!S.pending) S.arrived=TICK_MS;
            S.pending|=1u<<id;
        } else if (!incoming && *p=='\r') S.ready|=1u<<id;
    }
}

void irq(void) {
    if (!S.phase) { stock_irq(); return; }
    unsigned sr=UART[0];
    if (sr&63) {
        char b=UART[1];
        unsigned n=S.rx;
        if ((sr&32) && n<sizeof S.reply-1) {
            S.reply[n]=b;
            S.reply[n+1]=0;
            S.rx=n+1;
        }
    }
    if ((sr&128) && (UART[3]&128)) {
        if (S.tx) {
            UART[1]=(uint8_t)*S.cursor++;
            S.tx--;
        }
        if (!S.tx) UART[3]&=~128u;
    }
}

static void issue(unsigned phase,const char *cmd) {
    S.phase=phase;
    S.rx=0;
    S.reply[0]=0;
    S.since=TICK_MS;
    S.cursor=cmd;
    S.tx=length(cmd);
    __asm volatile("dmb" ::: "memory");
    UART[3]|=128;
}

__attribute__((section(".tail"),noinline)) static char *field(char *dst,unsigned index) {
    const char *p=S.raw;
    while (*p && index) if (*p++==FIELD_SEPARATOR) index--;
    if (*p=='-') *dst++=*p++;
    for (unsigned n=0;n<10 && *p>='0' && *p<='9';n++) *dst++=*p++;
    *dst++=',';
    return dst;
}

static void live(char *dst) {
    *dst++='[';
    runtime(S.raw);
    dst=field(dst,5);
    electrical(S.raw);
    // One-based fields in the stock electrical report. Pack mV and mA
    // are 24 and 25, PV watts 7 and 8, output watts 17 and 18.
    const char *order="\030\031\007\010\021\022";
    while (*order) dst=field(dst,*order++);
    cells(S.raw);
    for (unsigned i=1;i<=14;i++) dst=field(dst,i);
#ifdef INTEGRATED
    runtime(S.raw);
    const unsigned char settings[]={84,8,21,82,13};
    for (unsigned i=0;i<5;i++) dst=field(dst,settings[i]);
#endif
    dst[-1]=']';
    *dst=0;
}
static char *find(char *p,const char *s) {
    while (*p) {
        if (starts(p,s)) return p;
        p++;
    }
    return 0;
}

#ifdef INTEGRATED
// Reuse the stock command handler and its persistence rules. Only fixed
// templates reach it. Never pass an HTTP string into the MQTT parser.
extern void mqtt_task(void), discovery_task(void);
// Web clients get the next available meter gap. Stock MQTT dispatch
// continues even when we defer publishing discovery.
void schedule(void) {
    // Give initial MQTT queries, clock and CT pairing a quiet interval.
    if (MQTT_STATE!=3) { S.subscribed=0; mqtt_task(); return; }
    else if (!S.subscribed) S.subscribed=TICK_MS;
    // Discovery can collide with flash saves during changes to PB14/15.
    // Wait for four stable seconds before adding discovery traffic.
    unsigned pins=(*(volatile uint32_t *)0x40010c0c)>>14;
    if (S.outputs!=pins) {
        S.outputs=pins;
        S.changed=TICK_MS;
    }
    if (S.pending || S.phase ||
        (uint16_t)(TICK_MS-S.changed)<4000 ||
        (!SLOT && (uint16_t)(TICK_MS-S.subscribed)<12000)) mqtt_task();
#ifdef QUERY_CHECK
    else discovery_task();
    // In a running discovery cycle avoid stacking a full 500 ms stock
    // holdoff on top of a queued publish. Keep 400 ms for the reply.
    if (TX_BUSY && !TX_START && SLOT) TX_START=(TICK_MS-100u)|1u;
}
// JSON whitespace preserves the stock UART slot for solicited frames.
// The autonomous discovery sender and live HTTP reports remain compact.
static int padded(char *buf,int n,int pad) {
    if (n>0 && n+pad<1000) {
        while (pad--) buf[n++]=' ';
        buf[n]=0;
    }
    return n;
}
int reply_runtime(char *p) { S.check[5]=0; return padded(p,runtime(p),244); }
int reply_cells(char *p) { S.check[6]=0; return padded(p,cells(p),136); }
int reply_electrical(char *p) { S.check[7]=0; return padded(p,electrical(p),88); }
#else
    else {
        unsigned slot=SLOT;
        discovery_task();
        if (TX_BUSY && slot!=SLOT && TX_START) TX_START=(TX_START-180u)|1u;
    }
    // A compact cell response can release the radio just as the CT
    // starts its next poll. Leave a longer guard for this frame alone.
    if (TX_BUSY && !TX_START && !starts(RAW,"[13,")) TX_START=(TICK_MS-180u)|1u;
}
#endif
extern void command(char *, unsigned);
static inline void local_command(void) {
    format(S.cmd,"+QMTRECV: 0,0,\"marsforge/HMA-1/App/%s/ctrl\",%d,\"%s\"\r\n",
           ID,length(S.raw),S.raw);
    command(S.cmd,length(S.cmd));
}
static int apply_setting(unsigned k,unsigned value);
static int change(char *p) {
    unsigned k=*p++-'0';
    if (k>=5 || *p++!='/') return 400;
    unsigned value=0, digits=0;
    while (*p>='0' && *p<='9' && digits<3) {
        value=value*10+*p++-'0';
        digits++;
    }
    if (!digits || !starts(p," HTTP/1.") || value>(k==4?100:1)) return 400;
    S.check[k]=0;
    return apply_setting(k,value);
}
static int apply_setting(unsigned k,unsigned value) {
    static const char *const fields[]={"38,fktc","17,md","18,md","31,touchuan_disa","19,md"};
    if (MQTT_STATE!=3 || !SUBSCRIBED_ID[0]) return 503;
    runtime(S.raw);
    char before[16];
    *field(before,((const uint8_t[]){84,8,21,82,13})[k])=0;
    char expected[8];
    format(expected,"%d,",value);
    if (!starts(before,expected)) {
        format(S.raw,"cd=%s=%d",fields[k],value);
        local_command();
        runtime(S.raw);
        *field(before,((const uint8_t[]){84,8,21,82,13})[k])=0;
        if (!starts(before,expected)) return 409;
    }
    return 200;
}
#endif

#define HEAD "HTTP/1.0 200 OK\r\nCache-Control: no-store\r\nContent-Type: "
static void response(char *p) {
    char *buf=S.packet;
    if (starts(p,"GET / HTTP/1.")) {
        format(buf,HEAD "text/html\r\nContent-Encoding: gzip\r\nContent-Length: %d\r\n\r\n",SIZE_HTML);
        unsigned n=length(buf);
        for (unsigned i=0;i<SIZE_HTML;i++)
            buf[n+i]=i<FIRST?PAGE_A[i]:PAGE_B[i-FIRST];
        S.total=n+SIZE_HTML;
    } else {
        char *end=find(p,"\r\n\r\n");
        if (end) end[2]=0;
#ifdef INTEGRATED
        int write=starts(p,"POST /set/");
        if (!write && !starts(p,"GET /live HTTP/1."))
#else
        if (!starts(p,"GET /live HTTP/1."))
#endif
            format(buf,"HTTP/1.0 404 Missing\r\n\r\n");
        else if (!end || !find(p,"\r\nAuthorization: Bearer " TOKEN "\r\n"))
            format(buf,"HTTP/1.0 401 Unauthorized\r\n\r\n");
        else {
#ifdef INTEGRATED
            if (write) {
                int status=change(p+10);
                if (status!=200) {
                    format(buf,"HTTP/1.0 %d Rejected\r\n\r\n",status);
                    S.total=length(buf);
                    S.offset=0;
                    return;
                }
            }
#endif
            format(buf,HEAD "application/json\r\n\r\n");
            live(buf+length(buf));
        }
        S.total=length(buf);
    }
    S.offset=0;
}

static void send_part(void) {
    unsigned n=S.total-S.offset;
    if (n>1460) n=1460;
    format(S.cmd,"AT+QISEND=%d,%d,\"",S.client,n);
    char *p=S.cmd+length(S.cmd);
    const char *digits="0123456789abcdef";
    while (n--) {
        uint8_t c=S.packet[S.offset++];
        *p++=digits[c>>4]; *p++=digits[c&15];
    }
    *p++='"'; *p++='\r'; *p++='\n'; *p=0;
    issue(SEND,S.cmd);
}

// Leave energy accounting pending during the receive windows.
unsigned account(unsigned pending) {
    uint16_t a=AT_TIMER,m=METER_TIMER;
#ifdef INTEGRATED
    if (TX_BUSY && (uint16_t)(TICK_MS-TX_START)>=399 && (uint16_t)(TICK_MS-TX_START)<TX_WINDOW) return pending;
#endif
    if (S.phase || (m && (uint16_t)(TICK_MS-m)<100)) return pending;
#if !REGISTRATION_PAUSE_MS
    // Allow the UART to drain its last socket notification before erase.
    if (S.last && (uint16_t)(TICK_MS-S.last)<100) return pending;
#endif
    if (a && (uint16_t)(TICK_MS-a)<100) {
#if REGISTRATION_PAUSE_MS
        if (pending==3 && ACCOUNT[10]==3 && ACCOUNT[20]==3)
            S.quiet=a-(REGISTRATION_PAUSE_MS-500);
#endif
        return pending;
    }
#if REGISTRATION_PAUSE_MS
    if (!a && !S.held && RADIO_STATE==2 && pending==4) {
        S.held=1;
        S.quiet=TICK_MS;
    }
#endif
    ((void(*)(void))SAVE)();
    return 0;
}

void dispatch(void) {
    unsigned phase=S.phase;
    if (phase==IDLE) {
        if (!AT_TIMER && ACCOUNT[0]==4) return;
#if defined(INTEGRATED) && !defined(QUERY_CHECK)
        // After a previously active listener disconnects, allow an extra
        // 40 ms beyond one second for flash saves before the socket query.
        if (S.last && RADIO_STATE==3 && METER_STATE==30) {
            if (!S.quiet) S.quiet=TICK_MS|1;
            if ((uint16_t)(TICK_MS-S.quiet+1)<1040) return;
        } else if (RADIO_STATE==3) S.quiet=0;
#endif
#if REGISTRATION_PAUSE_MS
        if (RADIO_STATE!=2) S.held=0;
        if (S.quiet) {
            if ((uint16_t)(TICK_MS-S.quiet)<REGISTRATION_PAUSE_MS) return;
            S.quiet=0;
        }
#endif
        stock_task();
#ifdef INTEGRATED
        // Stock may discard a URC concurrent with another AT reply. Read
        // back once after normal dispatch, writing only if still different.
        for (unsigned i=0;S.listening && i<CHECK_COUNT;i++) {
            unsigned pending=S.check[i];
            if (!pending) continue;
            uint16_t elapsed=TICK_MS-(pending>>16);
            if (MQTT_STATE!=3 || elapsed>1500) { S.check[i]=0; continue; }
            if (elapsed<100) continue;
            if (TX_BUSY || AT_TIMER || METER_TIMER || RADIO_PENDING || AT_PENDING) return;
            S.check[i]=0;
            if (i<5) apply_setting(i,(uint16_t)pending-1);
#ifdef QUERY_CHECK
            else {
                format(S.raw,"cd=%d",(uint16_t)pending);
                local_command();
                TX_BUSY=1;
                TX_START=0;
            }
#endif
            return;
        }
        if (TX_BUSY || (TX_START && (uint16_t)(TICK_MS-TX_START)<450)) return;
#endif
        if (RADIO_STATE!=4) {
#if REGISTRATION_PAUSE_MS
            S.online=S.pending=S.listening=0;
#else
            S.pending=S.listening=0;
#endif
            return;
        }
#if REGISTRATION_PAUSE_MS
        // Give stock clock synchronisation priority after startup and reconnect.
        if (!S.online) S.online=TICK_MS;
#endif
        if ((S.listening && !S.pending) || !RADIO_READY || TX_BUSY || AT_TIMER ||
            METER_TIMER || RADIO_PENDING || AT_PENDING || METER_STATE==7 ||
            (uint16_t)(TICK_MS-S.last)<800) return;
        if (!S.listening) {
#if REGISTRATION_PAUSE_MS
            if (CLOCK_STATE!=2 && (uint16_t)(TICK_MS-S.online)<5000) return;
#endif
#ifdef INTEGRATED
            // Do not steal a pending CT reply during socket setup.
            if (METER_STATE==5 || METER_STATE==3 || DISPATCH_STATE==13) return;
#endif
            issue(OPEN,"AT+QIOPEN=3,\"TCP LISTENER\",\"0.0.0.0\",0,80,0\r\n");
        } else {
            // A TCP handshake precedes the request bytes. Wait for the
            // receive URC or reap an idle client after a bounded interval.
            unsigned clients=S.ready&S.pending;
            if (!clients) {
                if ((uint16_t)(TICK_MS-S.arrived)<1600) return;
                clients=S.pending;
            }
            // State 3 is still waiting for the meter response. State 8
            // has a 900 ms idle interval. Start near its leading edge.
            uint16_t start=METER_START, age=TICK_MS-start;
            if (METER_STATE==8 && (!start || age>160)) return;
            if (METER_STATE==3 && (!start || age<500 || age>1800)) return;
            if (METER_STATE==5 || DISPATCH_STATE==13) return;
            unsigned id=31-__builtin_clz(clients);
            S.pending&=~(1u<<id);
            S.client=id;
            format(S.cmd,"AT+QIRD=%d,1400\r\n",id);
            issue(READ,S.cmd);
        }
        return;
    }
    unsigned n=S.rx;
    unsigned expired=(uint16_t)(TICK_MS-S.since)>800;
    int ok=n>=4 && starts(S.reply+n-4,"OK\r\n");
    if (phase==READ) {
        // Only the trailer after the entire QIRD payload ends the reply.
        // Never interpret an HTTP header as an AT status.
        char *q=find(S.reply,"+QIRD: ");
        ok=0;
        if (q) {
            q+=7;
            unsigned bytes=0;
            while (*q>='0' && *q<='9') bytes=bytes*10+*q++-'0';
            if (bytes<=1400 && starts(q,"\r\n") && n>=q-S.reply+8+bytes)
                ok=starts(q+2+bytes,"\r\nOK\r\n");
        }
        if (!ok && !expired) return;
    }
    // CLOSE can be followed by a URC. OPEN completes asynchronously.
#ifdef INTEGRATED
    // After the two-part hex transfer the close notification can share
    // a receive buffer with the next meter packet. Drain it before polling.
    if (phase==CLOSE && S.total>=512 && (uint16_t)(TICK_MS-S.since)<150) return;
#endif
    if (phase==CLOSE) ok=find(S.reply,"OK\r\n")!=0;
    if (phase==OPEN) ok=find(S.reply,"+QIOPEN: 3,0")!=0;
    if (!expired && (S.tx || (!ok && !find(S.reply,"ERROR\r\n")))) return;
    if (S.tx) { UART[3]&=~128u; S.tx=0; }
    if (phase==OPEN) S.listening=ok;
    else if (phase==CLOSE) { /* release */ }
    else if (phase==RESTORE || phase==READ) {
        char *p=find(S.reply,"+QIRD: ");
        if (phase==READ && ok && p && (p=find(p,"\r\n"))) {
            response(p+2);
            if (S.total<512) {
                // All short responses contain only fixed ASCII and numbers.
                format(S.cmd,"AT+QISEND=%d,%d,\"%s\"\r\n",S.client,S.total,S.packet);
                issue(RESTORE,S.cmd);
            } else issue(HEX,"AT+QICFG=\"datatype\",1\r\n");
            return;
        }
        format(S.cmd,"AT+QICLOSE=%d\r\n",S.client);
        issue(CLOSE,S.cmd);
        return;
    } else {
        if (ok && S.offset<S.total) send_part();
        else issue(RESTORE,"AT+QICFG=\"datatype\",0\r\n");
        return;
    }
    S.last=TICK_MS; S.phase=IDLE;
}
