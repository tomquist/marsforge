"""Generate page-scoped Intel HEX for an external programmer from a full backup."""
import argparse
from pathlib import Path
from .build import check, digest
from .profile import SIZE
from .routing import dispatch_site
from .profile.targets import PAGE_EXPORT, TARGETS

BASE = 0x08000000
FLASH = 0x40000
PAGE = 0x800


def record(kind, address, data):
    raw = bytes([len(data)]) + address.to_bytes(2, 'big') + bytes([kind]) + data
    return ':' + raw.hex().upper() + f'{(-sum(raw)) & 255:02X}\n'


def hex_image(image, pages):
    lines = []
    bank = None
    for page in pages:
        if page < 0x7000 or page >= SIZE or page % PAGE:
            raise ValueError('invalid flash page')
        address = BASE + page
        if bank != address >> 16:
            bank = address >> 16
            lines.append(record(4, 0, bank.to_bytes(2, 'big')))
        for i in range(page, page + PAGE, 16):
            lines.append(record(0, i & 0xffff, image[i:i+16]))
    lines.append(record(1, 0, b''))
    return ''.join(lines)


def prepare(directory, backup):
    stock, patched = check(directory)
    if digest(stock) not in PAGE_EXPORT:
        raise ValueError('external page export limited to HMA-1 V230 and V232')
    binding = TARGETS[digest(stock)].binding
    route = dispatch_site(TARGETS[digest(stock)])
    if patched[route:route+4] != stock[route:route+4]:
        raise ValueError('power routing is restricted to emulation')
    hook = binding.telemetry.cell_hook if binding else None
    if hook is not None and patched[hook:hook+4] != stock[hook:hook+4]:
        raise ValueError('experimental balance_status is restricted to emulation')
    if len(backup) != FLASH or backup[:SIZE] != stock:
        raise ValueError('need a 256 KiB readback matching stock in the first 192 KiB')
    pages = [i for i in range(0, SIZE, PAGE) if stock[i:i+PAGE] != patched[i:i+PAGE]]
    return patched + backup[SIZE:], pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('backup', type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--export', type=Path, help='new directory for install and restore HEX files')
    group.add_argument('--verify-install', type=Path, metavar='READBACK')
    group.add_argument('--verify-restore', type=Path, metavar='READBACK')
    args = parser.parse_args()
    try:
        backup = args.backup.read_bytes()
        patched, pages = prepare(args.bundle, backup)
        if args.export:
            args.export.mkdir(mode=0o700)
            for name, image in [('install', patched), ('restore', backup)]:
                (args.export / (name + '.hex')).write_text(hex_image(image, pages), encoding='ascii')
                print(name, 'expected full flash SHA256', digest(image))
            print('Changed pages:', *(hex(BASE + p) for p in pages))
        else:
            actual = (args.verify_install or args.verify_restore).read_bytes()
            if actual != (patched if args.verify_install else backup):
                raise ValueError('full readback mismatch, keep target halted')
            print('Full readback verified', digest(actual))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
