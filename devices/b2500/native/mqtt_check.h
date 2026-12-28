// Only remember complete, idempotent setters and queries from the subscribed
// device. QIRD payload bytes never enter this observer. Do no flash work here.
static void remember(const char *line, unsigned size) {
    const char *p=line;
    static const char *const keys[]={"38 fktc=","17 md=","18 md=","31 touchuan_disa=","19 md="};
    static const char prefix[]="+QMTRECV: 0,0,\"marsforge/HMA-1/App/";
    if (MQTT_STATE!=3 || !starts(p,prefix)) return;
    p+=sizeof(prefix)-1;
    for (unsigned i=0;i<32;i++)
        if (!p[i] || p[i]!=ID[i] || p[i]!=SUBSCRIBED_ID[i]) return;
    if (ID[32] || !starts(p+32,"/ctrl\",")) return;
    p+=32+sizeof("/ctrl\",")-1;
#ifdef QUERY_CHECK
    if (starts(p,"4,\"cd=1\"\r") && p+9==line+size)
        S.check[5]=((uint32_t)TICK_MS<<16)|1;
    if (starts(p,"5,\"cd=13\"\r") && p+10==line+size)
        S.check[6]=((uint32_t)TICK_MS<<16)|13;
    if (starts(p,"5,\"cd=16\"\r") && p+10==line+size)
        S.check[7]=((uint32_t)TICK_MS<<16)|16;
#endif
    if (p[0]<'1' || p[0]>'2' || p[1]<'0' || p[1]>'9') return;
    unsigned n=(p[0]-'0')*10+p[1]-'0';
    if (p[2]!=',') return;
    p+=3;
    if (!starts(p,"\"cd=")) return;
    const char *body=++p;
    p+=3;
    for (unsigned i=0;i<5;i++) {
        if (!starts(p,keys[i])) continue;
        p+=length(keys[i]);
        unsigned value=0,digits=0;
        while (*p>='0' && *p<='9' && digits<3) {
            value=value*10+*p++-'0';
            digits++;
        }
        if (digits && p-body==n && starts(p,"\"\r") && p+2==line+size && value<=(i==4?100:1))
            S.check[i]=((uint32_t)TICK_MS<<16)|(value+1);
        break;
    }
}
