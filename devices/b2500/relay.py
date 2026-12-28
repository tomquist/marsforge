"""Version-locked, standalone MCU maintenance builds for BLE radio replacement."""
from dataclasses import dataclass
from pathlib import Path
from struct import pack
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from core.bundles import digest
from devices.fc41d.native import chain
from .balance import _call
from .build import apply
from .profile.targets import BASIC, LOCAL

DEFAULT_RADIO = '202409090159'
RADIOS = {
    DEFAULT_RADIO: 'FC41DAAR18A04M02_HM.bin_202409090159',
    '202512040635': 'FC41DAAR18A04M02_HM_BETA20251204.bin_202512040635',
    '202512040647': 'FC41DAAR18A05M02_HM.bin_202512040647',
    # The HMI-5 package has the same application as 0647.
    '202512040649': 'FC41DAAR18A05M02_HM.bin_202512040647',
}

FLASH = 0x08000000
USART1_VECTOR = 0x78D4


@dataclass(frozen=True)
class Layout:
    version_query: int
    save: int
    accounting: tuple[int, int]
    irq: int
    cloud: int
    end: int
    scratch: int


BINDINGS = {
    BASIC.sha256: Layout(0xe496, 0x25ab4, (0x1dbce, 0x1dd66), 0x24798, 0x13aac, 0x14c68, 0x2000dfa4),
    LOCAL.sha256: Layout(0xe686, 0x25ea8, (0x1de96, 0x1e02e), 0x24b8c, 0x13ce4, 0x14eb4, 0x2000dfb0),
}


def compile_relay(layout, size, root, radio):
    # Leave an inert BX LR at the retired cloud entry. All addresses below
    # are file offsets except the linker VMA and absolute Thumb pointers.
    entry = FLASH + layout.cloud + 4
    tool = 'arm-none-eabi-'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / 'plan.h').write_text(
            f'#define RADIO_VERSION "{RADIOS[radio]}"\n'
            f'#define RAM {layout.scratch}u\n#define TOTAL {size}u\n'
            f'#define SAVE {FLASH + layout.save + 1}u\n'
            '#define ROOT {' + ','.join(map(str, root)) + '}\n')
        source = Path(__file__).resolve().with_suffix('.c')
        run([tool+'gcc', '-Os', '-mcpu=cortex-m4', '-mthumb', '-ffreestanding', '-fno-builtin',
             '-nostdlib', '-Wall', '-Werror', '-I.', f'-Wl,-Ttext={entry:#x},-e,task',
             str(source), '-o', 'relay.elf'], cwd=tmp, check=True)
        run([tool+'objcopy', '-O', 'binary', '-j', '.text', '-j', '.rodata', 'relay.elf', 'relay.bin'],
            cwd=tmp, check=True)
        listing = check_output([tool+'nm', '--defined-only', 'relay.elf'], cwd=tmp, text=True)
        symbols = {name: int(addr, 16)-FLASH for addr, kind, name in
                   (line.split() for line in listing.splitlines()) if kind == 'T'}
        code = bytes.fromhex('704700bf') + (path / 'relay.bin').read_bytes()
    if layout.cloud + len(code) > layout.end:
        raise ValueError('relay exceeds cloud task slot')
    return code, symbols


def build(stock, image, *, radio=DEFAULT_RADIO):
    if radio not in RADIOS:
        raise ValueError('unsupported starting FC41D firmware')
    key = digest(stock)
    if key not in BINDINGS:
        raise ValueError('requires exact V230.7 or V232.2 stock MCU')
    layout = BINDINGS[key]
    root, _ = chain(image)
    code, symbols = compile_relay(layout, len(image), root, radio)
    site = layout.version_query
    base = layout.cloud
    # Both versions enter the same power-up substate. Return through its
    # original "still pending" epilogue, leaving normal radio tasks inactive.
    changes = [
        (site, bytes.fromhex('4ff4fa711aa0'), _call(site, symbols['task']) + bytes.fromhex('2ae0')),
        (USART1_VECTOR, pack('<I', FLASH + layout.irq + 1), pack('<I', FLASH + symbols['irq'] + 1)),
        (base, stock[base:base+len(code)], code),
    ]
    for at in layout.accounting:
        changes.append((at, _call(at, layout.save) + b'\0\x20', _call(at, symbols['account']) + b'\0\xbf'))
    result = apply(stock, changes)
    return result, dict(starting_radio=radio, stock_sha256=key, sha256=digest(result), ota_sha256=digest(image),
                        root=root.hex(), code_bytes=len(code), slot_bytes=layout.end-base)
