"""Rebuild the two HMA-1 routing objects with Arm GNU 10.3.1."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

NATIVE = Path(__file__).resolve().parents[1] / 'devices/b2500/native'


def compile_object(basic):
    base = 0x0802d3a0 - (0x2ac if basic else 0)
    pv, output = (0x08029e24,0x08016c9c) if basic else (0x0802a230,0x08016ee8)
    with tempfile.TemporaryDirectory() as tmp:
        ld = Path(tmp)/'routing.ld'
        ld.write_text(f"""
        pv_resume = {pv+4};
        output_resume = {output+4};
        direct_resume = {pv+132};
        delegate = 0x08007b8e;
        SECTIONS {{ .text {base} : {{ *(.text*) *(.rodata*) }} }}
        """)
        subprocess.run(['arm-none-eabi-gcc','-Os','-mcpu=cortex-m4','-mthumb','-nostdlib',
                        *(['-DCOMPACT'] if basic else []), '-T',ld,NATIVE/'routing.S',NATIVE/'routing.c',
                        '-o','routing.elf'],cwd=tmp,check=True)
        subprocess.run(['arm-none-eabi-objcopy','-O','binary','routing.elf','routing.bin'],cwd=tmp,check=True)
        symbols = subprocess.check_output(['arm-none-eabi-nm','-g','routing.elf'],cwd=tmp,text=True)
        offsets = {name:int(addr,16)-base for addr,kind,name in map(str.split,symbols.splitlines()) if kind=='T'}
        code = (Path(tmp)/'routing.bin').read_bytes()
        if len(code)>1070:
            raise ValueError('routing object exceeds duplicate table')
        sources = {name:hashlib.sha256((NATIVE/name).read_bytes()).hexdigest()
                   for name in ('routing.c','routing.S')}
        return dict(offsets=offsets, code=code.hex(),sources=sources)


if __name__ == '__main__':
    for name in ('compact_mqtt','local_mqtt'):
        out = NATIVE/'objects'/name/'routing.json'
        out.write_text(json.dumps(compile_object(name=='compact_mqtt'),indent=2,sort_keys=True)+'\n')
