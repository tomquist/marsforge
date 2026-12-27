"""Paired early boot comparison, with a fixed identity and isolated radios."""
import argparse
import json
from multiprocessing import Pool
from pathlib import Path
from .build import build, digest
from .catalog import CATALOG
from .matrix import RECIPE

def memory_signature(ram, image, app):
    # The legacy loader copies the header to 0x20000018 on startup.
    # Normalize only a verified length, checksum and both magic words.
    if (app == 0x2800 and ram[0x18:0x28] == image[0x2000:0x2010]
            and ram[0x20:0x28] == bytes.fromhex("4433221188776655")):
        return digest(ram[:0x1c]+bytes(4)+ram[0x20:]), True
    return digest(ram), False


def sample(image, app):
    from marsemu import Emulator
    from marsemu.fc41d.net import Network
    device = Emulator(image,idle_skip=False,uid=bytes(range(12)),network=Network(http='offline', mqtt='offline', sockets='offline'))
    cpu = device.machine
    original = cpu.flash_bytes()
    state = []
    for _ in range(5):
        device.run(0.002)
        pins = [cpu.bus.get('GPIOB').pin_out(n) for n in (6,7,12,13,14,15)]
        ram, normalized = memory_signature(cpu.read(cpu.sram_base,cpu.sram_size),image,app)
        state.append(dict(pc=hex(cpu.pc), resets=cpu.reset_count, cycles=cpu.clock.cycles,
                          irq=cpu.exc_count, pins=pins, fault=cpu.fault,
                          ram=ram, checksum_copy=normalized))
    final=cpu.flash_bytes()
    writes={hex(i):digest(final[i:i+2048]) for i in range(0,len(final),2048)
            if final[i:i+2048]!=original[i:i+2048]}
    return dict(model=device.profile.name,samples=state,changed_pages=writes)


def compare(item):
    sha,path=item
    stock=path.read_bytes()
    if digest(stock)!=sha:
        raise ValueError('fingerprint mismatch')
    candidate,_=build(stock, RECIPE)
    app=CATALOG[sha]["app"]
    before,after=sample(stock,app),sample(candidate,app)
    failures=[]
    if before['changed_pages']!=after['changed_pages']:
        failures.append('different flash changes')
    if any(int(i,16)<len(stock) for i in before['changed_pages']):
        failures.append('distribution write')
    for i,(a,b) in enumerate(zip(before['samples'],after['samples'])):
        if a['fault'] or b['fault'] or a['resets']!=1 or b['resets']!=1:
            failures.append('fault or reset')
        failures.extend(f'{2*(i+1)}ms {k}' for k in a if a[k]!=b[k])
    if before['model'] != after['model']:
        failures.append('model mismatch')
    return dict(stock=sha,patched=digest(candidate),status='review' if failures else 'pass',
                differences=failures,baseline=before,candidate=after if after!=before else 'identical')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('--jobs',type=int,default=1)
    args=parser.parse_args()
    pairs=[(s,args.archive/v['files'][0]) for s,v in CATALOG.items() if v['layout']!='migration']
    with Pool(args.jobs,maxtasksperchild=5) as pool:
        for record in pool.imap(compare,pairs):
            print(json.dumps(record),flush=True)

if __name__=='__main__':
    main()
