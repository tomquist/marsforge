"""Exercise the actual MCU observer against complete and malformed UART lines."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from devices.b2500.integrated import NATIVE


@unittest.skipUnless(shutil.which('cc'), 'requires host C compiler')
class Observer(unittest.TestCase):
    def test_setters(self):
        harness = r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define ID "1234567890abcdef1234567890abcdef"
#define SUBSCRIBED_ID ID "/ctrl"
#define TICK_MS 65535
#define MQTT_STATE 3
#define length strlen
#define QUERY_CHECK
struct { uint32_t check[8]; } S;
int starts(const char *p, const char *s) { return !strncmp(p,s,strlen(s)); }
#include "mqtt_check.h"
int main(void) {
    char line[128];
    while (fgets(line,sizeof line,stdin)) {
        memset(&S,0,sizeof S);
        remember(line,strlen(line)-1);
        for (int i=0;i<8;i++) printf("%u ", S.check[i]);
        puts("");
    }
}
'''
        def frame(body, ident='1234567890abcdef'*2):
            return f'+QMTRECV: 0,0,"marsforge/HMA-1/App/{ident}/ctrl",{len(body)},"{body}"\r'

        valid = ['cd=38 fktc=1','cd=17 md=0','cd=18 md=1','cd=31 touchuan_disa=1','cd=19 md=100',
                 'cd=1', 'cd=13', 'cd=16']
        sample = frame(valid[4])
        cases = [frame(b) for b in valid]
        cases += [sample[:-1], sample+'x', sample.replace(',12,',',11,'),
                  sample.replace('0,0,','1,0,'), frame(valid[0], 'b'*32),
                  frame('cd=17 md=2'), frame('cd=19 md=101'), frame('cd=19 md=-1'),
                  frame('cd=19 md=1,md=0'), frame('cd=38 fktc='), frame('cd=90 md=1'), frame('cd=12'), frame('cd=16 '), frame('cd=13', 'a'*32)]
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'observer'
            subprocess.run(['cc','-Wall','-Werror','-I',str(NATIVE),'-x','c','-','-o',str(exe)],
                           input=harness, text=True, check=True)
            result = subprocess.check_output([exe], input='\n'.join(cases)+'\n', text=True)
        self.assertEqual(len(result.splitlines()),len(cases))
        for i,line in enumerate(result.splitlines()):
            expected = [0]*8
            if i<len(valid):
                expected[i] = (65535<<16) | (int(i<5)+int(valid[i].split('=')[-1]))
            self.assertEqual(list(map(int,line.split())), expected, cases[i])
