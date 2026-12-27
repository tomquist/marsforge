"""Marsemu test for the older B2500 bootloader with staged applications."""
import argparse
import json
from pathlib import Path
import struct
from .build import check, checksum, digest

HEADER, APP, STAGING = 0x2000, 0x2800, 0x1E000
LOADER = 'a15df8666a6d8d3941588df8eb8ed04fab59c352bf9b42cf08bc8e20a7229fe8'


def simulate(source, target, *, resume=False, checkpoint=None, instrument=None):
    from marsemu import Emulator
    if digest(source[:HEADER]) != LOADER or target[:HEADER] != source[:HEADER]:
        raise ValueError('unsupported loader')
    if not APP < len(target) <= STAGING or target[HEADER+4:HEADER+8] != checksum(target, APP):
        raise ValueError('invalid application')
    device = Emulator(source, cpi=4, idle_skip=False, uid=bytes(range(12)))
    cpu = device.machine
    # Model the completed download and update request. All subsequent
    # copying, validation, metadata changes and reset run on the MCU.
    if not resume:
        cpu.load_flash(target[APP:].ljust(STAGING-APP, b'\xff'), STAGING)
        header = bytearray(target[HEADER:APP])
        struct.pack_into('<I', header, 16, 2)
        cpu.load_flash(bytes(header), HEADER)
    flash = cpu.bus.get("FLASH")
    if instrument:
        instrument(cpu)
    if checkpoint:
        erase = flash._erase
        def monitor(addr, size):
            checkpoint(addr - cpu.flash_base, size, cpu.flash_bytes())
            erase(addr, size)
        flash._erase = monitor
    cpu.set_idle_loop(0x08000684)
    entry = int.from_bytes(target[APP+4:APP+8], 'little') & ~1
    entered = []
    cpu.add_code_hook(entry, lambda m: entered.append(m.reset_count))
    resets = cpu.reset_count
    device.run(6, until=lambda: bool(entered))
    output = cpu.flash_bytes()
    if cpu.fault or flash._warned:
        raise ValueError(f'flash or CPU fault {cpu.fault} {flash._warned}')
    if output[:HEADER] != source[:HEADER] or output[APP:len(target)] != target[APP:]:
        raise ValueError(f'bootloader copy failed at PC {cpu.pc:#x}')
    if output[HEADER:HEADER+20] != target[HEADER:HEADER+20] or entered != [resets + 1]:
        raise ValueError(f'boot metadata or app entry mismatch {output[HEADER:HEADER+20].hex()} {entered} {resets} {cpu.pc:#x}')
    return output, dict(source=digest(source), flash=digest(output), application=digest(target[APP:]),
                        bytes=len(target)-APP, entry=hex(entry), reset=True,
                        distribution_match=target == output[:len(target)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    try:
        stock, patched = check(parser.parse_args().bundle)
        installed, first = simulate(stock, patched)
        restored, second = simulate(installed, stock)
        print(json.dumps(dict(install=first, restore=second), indent=2))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
