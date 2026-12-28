/* HMA-1 V232.2 only. Called in foreground, after the stock MQTT task.
 * No interrupt, GPIO, power-management or battery-control writes. */
#include <stdint.h>
#define ATTR(name) __attribute__((section("." #name),used))
#define BYTE(a) (*(volatile uint8_t *)(a))
#define HALF(a) (*(volatile uint16_t *)(a))
#define RAW ((char *)0x2000dfad)
#define AT ((char *)0x2000e3ad)
#define ID ((const char *)0x2000d826)
/* Last nine bytes of the report buffer. Cleared on MQTT setup. */
#define LAST HALF(0x2000e3a4)
#define SLOT BYTE(0x2000e3a6)

extern void mqtt_task(void);
extern int format(char *, const char *, ...);
extern unsigned length(const char *);
extern void send_line(const char *);
extern int runtime(char *), cells(char *), electrical(char *);

struct sensor { uint8_t report, field; char name[14], unit[4]; };
static const struct sensor fields[] ATTR(table) = {
    {1,5,"Charge","%"}, {1,3,"Solar 1","W"}, {1,4,"Solar 2","W"},
    {1,17,"Output 1","W"}, {1,18,"Output 2","W"},
    {16,24,"Pack voltage","mV"}, {16,25,"Pack current","mA"},
    {16,33,"Heatsink 1","ADC"}, {16,34,"Heatsink 2","ADC"},
    {13,49,"Balance mask",""}, {13,50,"Monitor flags",""},
    {1,43,"Coolest","°C"}, {1,44,"Warmest","°C"},
    {1,16,"Capacity","Wh"}, {1,83,"WiFi","dBm"},
};
static const char config[] ATTR(config) =
#ifdef CONTROLS
    "{\"name\":\"%s\",\"uniq_id\":\"mf_%s_%d\",\"stat_t\":\"mf/%s/%d\","
    "\"val_tpl\":\"{{%s|default('unknown')}}\",\"unit_of_meas\":\"%s\","
#else
    "{\"name\":\"%s\",\"uniq_id\":\"mf_%s_%d\",\"stat_t\":\"mf/%s/%d\","
    "\"val_tpl\":\"{{value_json[%d]|default('unknown')}}\",\"unit_of_meas\":\"%s\","
#endif
    "\"exp_aft\":90,\"dev\":{\"ids\":[\"mf_%s\"],\"name\":\"B2500\",\"mf\":\"Marstek\"}}";
static const char publish[] ATTR(commands) =
    "AT+QMTPUB=0,0,0,1,\"homeassistant/sensor/%s/%d/config\",%d,\"%s\"\r\n";
static const char state[] ATTR(commands) =
    "AT+QMTPUB=0,0,0,0,\"mf/%s/%d\",%d,\"%s\"\r\n";

#ifdef CONTROLS
/* The original handler consumes these commands from its App subscription.
 * Only the two routing switches use flash. Keep export opt-in in HA. */
static const char routing_label[] ATTR(render_data) = "Full battery passthrough";
static const char charge_label[] ATTR(table) = "Charge first";
static const char adaptive_label[] ATTR(config_extra) = "Adaptive power";
static const char surplus_label[] ATTR(config_extra) = "Surplus feed-in";
static const char depth_label[] ATTR(config_extra) = "Discharge depth";
static const char number_type[] ATTR(settings) = "number";
static const char switch_type[] ATTR(settings) = "switch";
static const char spread[] ATTR(settings) = "value_json[1:15]|max-value_json[1:15]|min";
static __attribute__((noinline)) void ATTR(render) sensor_config(
        unsigned k, const char *name, unsigned report, unsigned index, const char *unit) {
    char field[16];
    const char *expression = field;
    /* The main pack occupies positions 1 through 14. */
    if (k == 29) {
        name = "Cell spread";
        expression = spread;
    } else format(field,"value_json[%d]",index);
    format(RAW,config,name,ID,k,ID,report,expression,unit,ID);
}
static const char control_config[] ATTR(settings) =
    "{\"name\":\"%s\",\"uniq_id\":\"mf_%s_%d\",\"stat_t\":\"mf/%s/1\","
    "\"val_tpl\":\"{{value_json[%d]}}\",\"dev\":{\"ids\":[\"mf_%s\"]},"
    "\"cmd_t\":\"marsforge/HMA-1/App/%s/ctrl\",%s}";
static const char control_at[] ATTR(table) =
    "AT+QMTPUB=0,0,0,1,\"homeassistant/%s/%s/%d/config\",%d,\"%s\"\r\n";
#define TOGGLE(command) "\"pl_on\":\"" command "1\",\"pl_off\":\"" command "0\",\"stat_on\":\"1\",\"stat_off\":\"0\""
static const char routing[] ATTR(settings) = TOGGLE("cd=38,fktc=");
static const char charge[] ATTR(table) = TOGGLE("cd=17,md=");
static const char adaptive[] ATTR(settings) = TOGGLE("cd=18,md=");
static const char surplus[] ATTR(settings) =
    "\"en\":false,\"pl_on\":\"cd=31,touchuan_disa=0\",\"pl_off\":\"cd=31,touchuan_disa=1\",\"stat_on\":\"0\",\"stat_off\":\"1\"";
static const char depth[] ATTR(settings) =
    "\"cmd_tpl\":\"cd=19,md={{value|int}}\",\"min\":0,\"max\":100,\"mode\":\"box\",\"unit_of_meas\":\"%\"";
static const struct { unsigned field; const char *name, *options; } controls[] ATTR(settings) = {
    {84,routing_label,routing}, {8,charge_label,charge},
    {21,adaptive_label,adaptive}, {82,surplus_label,surplus},
    {13,depth_label,depth}
};
static __attribute__((noinline)) void ATTR(render) control(unsigned k) {
    unsigned i = k - 30;
    format(RAW,control_config,controls[i].name,ID,k,ID,controls[i].field,ID,ID,controls[i].options);
    format(AT,control_at,i==4?number_type:switch_type,ID,k,length(RAW),RAW);
}
#endif

#ifdef EXTENDED
extern int forecast_cells(char *raw);
/* New readings occupy a fourth pass of the existing 16-slot cycle. */
static const struct { uint8_t field; char name[22], unit[3]; } more[] ATTR(telemetry) = {
    {40,"Meter connected",""}, {41,"Adaptive target","W"}, {42,"Grid reading","W"},
    {54,"Meter state",""}, {45,"Charge temp alarm",""}, {46,"Discharge temp alarm",""},
    {77,"Power limited",""}, {81,"Meter type",""},
    {85,"Marsforge version",""}, {86,"Import target","W"}, {87,"Import deadband","W"},
    {88,"Import step cap","W"}, {89,"Spread alert level","mV"}
};
/* Three immutable halfwords in the recipe, including a zero policy. */
#define SETTINGS ((volatile const uint16_t *)0x0802f020)
#ifdef LIVE
extern unsigned policy_read(void);
static const char tail[] ATTR(extra) = ",6,%d,%d,%d,%d]";
static const char import_name[] ATTR(policy_data) = "Set import target";
static const char deadband_name[] ATTR(policy_data) = "Set import deadband";
#define OPTION(key,limit) "\"cmd_tpl\":\"cd=90," key "={{value|int}}\",\"min\":0,\"max\":" limit ",\"mode\":\"box\",\"unit_of_meas\":\"W\""
static const char import_option[] ATTR(policy_data) = OPTION("i","100");
static const char deadband_option[] ATTR(policy_data) = OPTION("d","15");
static __attribute__((noinline)) void ATTR(policy_ui) policy_number(unsigned k) {
    format(RAW,control_config,k==56?import_name:deadband_name,ID,k,ID,k+30,ID,ID,
           k==56?import_option:deadband_option);
    format(AT,control_at,number_type,ID,k,length(RAW),RAW);
}
#else
static const char tail[] ATTR(extra) = ",5,%d,%d,%d,%d]";
#endif
static __attribute__((noinline)) void ATTR(extension) extended_runtime(char *raw) {
    runtime(raw);
    unsigned n = length(raw);
    if (n && n < 975 && raw[n-1] == ']') {
#ifdef LIVE
        unsigned pair = policy_read();
        format(raw+n-1,tail,pair & 65535,pair >> 16,SETTINGS[2],HALF(0x0802edfe));
#else
        format(raw+n-1,tail,SETTINGS[0],SETTINGS[1],SETTINGS[2],HALF(0x0802edfe));
#endif
    }
}
static const char labels[][23] ATTR(extra) = {
    "Balance host mode", "Balance threshold", "Estimated balance mask", "Cell spread alert"
};
#ifdef DETAIL
static const char detail_labels[][19] ATTR(extra) = {
    "Thermal flags", "Lowest voltage", "Highest voltage", "Est. balance count"
};
#endif
static __attribute__((noinline)) void ATTR(extension) extra(unsigned k) {
    if (k < 35) {
        control(k);
        return;
    }
#ifdef DETAIL
#ifdef LIVE
    if (k >= 56) {
        policy_number(k);
        return;
    }
#endif
    if (k >= 52)
        sensor_config(k,detail_labels[k-52],13,k+3,(k==53 || k==54)?"mV":"");
    else
#endif
    if (k < 39)
        sensor_config(k,labels[k-35],13,k+16,k==36?"mV":"");
    else
        sensor_config(k,more[k-39].name,1,more[k-39].field,more[k-39].unit);
    format(AT,publish,ID,k,length(RAW),RAW);
}
#endif

void ATTR(task) task(void) {
    mqtt_task();
    if (BYTE(0x20007c8e)!=1 || BYTE(0x20007c90)!=4 || BYTE(0x20007c9c) ||
        BYTE(0x20007d2d)!=3 || BYTE(0x20007d34)!=2 || BYTE(0x20007d44) ||
        BYTE(0x20007d03) || BYTE(0x20007da3)==9) return;
    uint16_t now = HALF(0x20007872);
    /* Leave the radio to the stock clock and meter tasks at startup.
     * Also pause before each new round of discovery after slot wrap. */
    unsigned slot = SLOT;
    uint16_t last = LAST, age = now - last;
    if (!slot) {
        if (!last) { LAST = now; return; }
        if (age < 5000) return;
    }
    /* One frame per slot. The builder writes a 10..30 s cycle in 16 slots. */
    uint16_t period = HALF(0x0802f7a8);
    if (age < period) return;
    /* Yield to the shared AT dispatcher and meter send, receive and read.
     * CT002 state 8 waits 900 ms. Leave room for the transmit guard. */
    unsigned ct = BYTE(0x20007d7e);
    if (HALF(0x20007dbc) || HALF(0x20007dc6) || BYTE(0x20007da3)==13 ||
        ct==5 || ct==7) return;
    uint16_t start = HALF(0x20007d92), elapsed = now - start;
    if (ct==8 && (!start || elapsed > 740)) return;
    /* A missing meter can leave state 3 waiting for 2700 ms.
     * Reserve the first 500 ms for replies and avoid the retry edge. */
    if (ct==3 && (!start || (uint16_t)(elapsed - 500) > 2000)) return;
    /* Preserve cadence across a short deferral. Discard longer backlogs. */
    LAST = age > period + 450 ? now : last + period;
    SLOT = slot + 1;  /* wraps at 256 for periodic rediscovery */
    unsigned n = slot % 16;
#ifdef LIVE
    if (n >= 3 && slot >= 73) return;
#elif defined(DETAIL)
    if (n >= 3 && slot >= 71) return;
#elif defined(EXTENDED)
    if (n >= 3 && slot >= 64) return;
#else
    if (n >= 3 && slot >= 48) return;
#endif
    /* Use the subscribed ID only for the verified default radio profile. */
    for (unsigned i=0; i<32; ++i) {
        unsigned char c = ID[i];
        if (c != BYTE(0x2000dd35 + i)) return;
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return;
    }
    if (ID[32] || BYTE(0x2000dd55) != '/') return;
    if (n < 3) {
        unsigned kind = n==0 ? 1 : n==1 ? 13 : 16;
#ifdef EXTENDED
        if (!n) extended_runtime(RAW);
        else if (n==1) forecast_cells(RAW);
#else
        if (!n) runtime(RAW);
        else if (n==1) cells(RAW);
#endif
        else electrical(RAW);
        format(AT,state,ID,kind,length(RAW),RAW);
    } else {
        unsigned k = slot/16*13 + n-3;
        const unsigned fixed = sizeof fields / sizeof fields[0];
#ifdef EXTENDED
        if (k >= 30) { extra(k); goto transmit; }
#elif defined(CONTROLS)
        if (k >= 35) return;
        if (k >= 30) { control(k); goto transmit; }
#else
        if (k >= fixed+14) return;
#endif
        char cell[12];
        const char *name, *unit;
        unsigned report, index;
        if (k < fixed) {
            const struct sensor *f = &fields[k];
            report=f->report; index=f->field; name=f->name; unit=f->unit;
        } else {
            index=k-fixed+1; report=13; unit="mV"; name=cell;
            format(cell,"Cell %d",index);
        }
#ifdef CONTROLS
        sensor_config(k,name,report,index,unit);
#else
        format(RAW,config,name,ID,k,ID,report,index,unit,ID);
#endif
        format(AT,publish,ID,k,length(RAW),RAW);
    }
#ifdef CONTROLS
transmit:
#endif
    send_line(AT);
    BYTE(0x20007c9c)=1;
    /* A full 500 ms busy window on every announcement starves CT polls.
     * Backdate only our own window by 399 or 400 ms. The low bit keeps
     * the timer nonzero across wrap so it cannot restart for 500 ms. */
    HALF(0x20007c9e)=(uint16_t)(now - 400) | 1;
}
