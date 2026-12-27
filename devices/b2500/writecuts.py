"""Marsemu only. Capture real in-progress flash page states and cold boot them."""
import argparse
import json
from pathlib import Path
from . import ota, staged
from .build import check, digest


class Capture:
    def __init__(self, pages):
        self.pages = pages
        self.images = {}

    def __call__(self, cpu):
        controller = cpu.bus.get('FLASH')
        original = controller._erase
        def erase(addr, size):
            original(addr, size)
            index = addr - cpu.flash_base
            if index in self.pages:
                self.images[f'{index:#x}-erased'] = cpu.flash_bytes()
        controller._erase = erase
        for offset, middle in self.pages.items():
            def observe(event, addr=offset, point=middle):
                if event.addr == cpu.flash_base + addr + point:
                    self.images[f'{addr:#x}-partial'] = cpu.flash_bytes()
            cpu.add_mem_hook(cpu.flash_base + offset + middle, observe, 1)


def metadata_boot(image,target):
    from marsemu import Emulator
    device = Emulator(image, cpi=4, idle_skip=False, uid=bytes(range(12)))
    cpu = device.machine
    cpu.set_idle_loop(0x08000684)
    entry = int.from_bytes(target[staged.APP+4:staged.APP+8],'little') & ~1
    entered=[]
    cpu.add_code_hook(entry,lambda m: entered.append(m.reset_count))
    device.run(30,until=lambda: bool(entered))
    final=cpu.flash_bytes()
    return dict(entered=bool(entered),seconds=round(device.time,4),pc=hex(cpu.pc),
                status=cpu.stop_reason,profile=device.profile.name, resets=cpu.reset_count-1, fault=cpu.fault,
                metadata_match=final[staged.HEADER:staged.HEADER+20]==target[staged.HEADER:staged.HEADER+20],
                app_match=final[staged.APP:len(target)]==target[staged.APP:])


def run(source,target,is_ble):
    start = ota.APP if is_ble else staged.APP
    index = next(i for i in range(start,len(target),ota.PAGE)
                 if source[i:i+ota.PAGE]!=target[i:i+ota.PAGE])
    capture=Capture({index:1024} if is_ble else {index:1024, staged.HEADER:16})
    if is_ble:
        ota._simulate('install',source,target,interrupt=True,instrument=capture)
    else:
        expected,_=staged.simulate(source,target,instrument=capture)
    if len(capture.images)!=2*len(capture.pages):
        raise ValueError(f'not all checkpoints observed {list(capture.images)}')
    cases={}
    for name,image in capture.images.items():
        page=int(name.split('-')[0],16)
        body=image[page:page+2048]
        if name.endswith('erased'):
            if body!=b'\xff'*2048:
                raise ValueError('erase not observed')
        elif body in (b'\xff'*2048,target[page:page+2048]):
            raise ValueError('partial image not observed')
        if is_ble:
            out,record=ota._simulate('cold',image,source,pending=False,probe=True)
            if out[:len(source)]!=image[:len(source)]:
                raise ValueError('unexpected distribution write')
        elif page==staged.HEADER:
            record=metadata_boot(image,target)
        else:
            out,_=staged.simulate(image,target,resume=True)
            record=dict(restored_target=out==expected)
            if not record['restored_target']:
                raise ValueError('resume diverged')
        cases[name]=dict(flash=digest(image),**record)
    return dict(source=digest(source),target=digest(target),cases=cases)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle',type=Path)
    args=parser.parse_args()
    stock,image=check(args.bundle)
    if digest(stock[:ota.HEADER]) in ota.LOADERS:
        report=dict(install=run(stock,image,True))
    elif digest(stock[:staged.HEADER])==staged.LOADER:
        installed,_=staged.simulate(stock,image)
        report=dict(install=run(stock,image,False),restore=run(installed,stock,False))
    else:
        parser.error('no supported loader')
    print(json.dumps(report,indent=2))

if __name__=='__main__':
    main()
