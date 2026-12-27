"""Model file replacement and restore for early HMB images. No OTA loader."""
import argparse
import json
from pathlib import Path
from .catalog import CATALOG
from .build import activate, build, digest, save
from .matrix import RECIPE
import tempfile


def run(stock, sha):
    from marsemu import Emulator
    if digest(stock) != sha or CATALOG[sha]['layout'] != 'single':
        raise ValueError('expected a catalogued single application')
    image,manifest=build(stock, RECIPE)
    record=dict(stock=sha,patched=digest(image),method='file only')
    with tempfile.TemporaryDirectory() as tmp:
        bundle=Path(tmp)/'bundle'
        save(bundle,stock,image,manifest)
        for key,target in [('install',image),('restore',stock)]:
            activate(bundle,rollback=(key=='restore'))
            data=(bundle/'active.bin').read_bytes()
            if data!=target:
                raise ValueError('file activation failed')
            dev=Emulator(data,uid=bytes(range(12)),idle_skip=False)
            cpu=dev.machine
            if cpu.flash_bytes()[:len(data)]!=target:
                raise ValueError('flash readback failed')
            dev.run(0.01)
            if (cpu.fault or cpu.reset_count!=1 or not cpu.flash_base<=cpu.pc<cpu.flash_base+len(data)
                    or cpu.flash_bytes()[:len(data)]!=target):
                raise ValueError('unexpected boot or write')
            record[key]=dict(pc=hex(cpu.pc),readback=digest(cpu.flash_bytes()[:len(data)]))
    return record

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    args=parser.parse_args()
    for sha,entry in CATALOG.items():
        if entry['layout']=='single':
            print(json.dumps(run((args.archive/entry['files'][0]).read_bytes(),sha)),flush=True)
