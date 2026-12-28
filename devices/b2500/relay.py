"""Version-locked, dedicated and on-demand MCU builds for BLE radio replacement."""
from dataclasses import dataclass
from pathlib import Path
from struct import pack
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from core.bundles import digest
from devices.fc41d.native import chain
from .balance import _call
from .build import apply
from . import reclaim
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


@dataclass(frozen=True)
class Hooks:
    task: int
    calls: tuple[int, int]
    receive: int
    state: int
    post: int
    post_call: int
    system_init: int
    output_save: int
    registration_pause_ms: int


HOOKS = {
    BASIC.sha256: Hooks(0xe824, (0x29550, 0x298fe), 0xe6ac, 0x20007c84, 0x14300, 0x13bb4, 0x221fd,
                        0x1deda, 1000),
    LOCAL.sha256: Hooks(0xea14, (0x29958, 0x29d06), 0xe89c, 0x20007c90, 0x1454c, 0x13dec, 0x225f1,
                        0x1e1a2, 0),
}


def trigger(key):
    if not isinstance(key, bytes) or len(key) != 16:
        raise ValueError('activation file must contain 16 random bytes')
    return b'MF!:' + key.hex().upper().encode()


def compile_relay(target, size, root, radio, hooks=None, key=None, extra=None):
    # Leave an inert BX LR at the retired cloud entry. All addresses below
    # are file offsets except the linker VMA and absolute Thumb pointers.
    layout = BINDINGS[target.sha256]
    entry = FLASH + layout.cloud + 4
    defines = ''
    flags = []
    ram = layout.scratch
    if hooks:
        entry = FLASH + hooks.post
        ram = 0x20012000  # above both initial stack pointers in 144 KiB SRAM
        flags = [f'-Wl,--section-start=.extra={FLASH+extra:#x}']
        defines = f"""#define ON_DEMAND
#define SYSTEM_INIT {FLASH+hooks.system_init}u
#define STOCK_BYTE {FLASH+hooks.receive+1}u
#define STOCK_TASK {FLASH+hooks.task+1}u
#define STOCK_IRQ {FLASH+layout.irq+1}u
#define RADIO_RAM {hooks.state}u
#define AT_TIMER (*(volatile uint16_t *){target.binding.telemetry.at_timer}u)
#define REGISTRATION_PAUSE_MS {hooks.registration_pause_ms}
#define ACCOUNT ((volatile uint8_t *){target.binding.telemetry.accounting}u)
#define TRIGGER "{trigger(key).decode()}"
"""
    tool = 'arm-none-eabi-'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path / 'plan.h').write_text(
            defines + f'#define RADIO_VERSION "{RADIOS[radio]}"\n'
            f'#define RAM {ram}u\n#define TOTAL {size}u\n'
            f'#define SAVE {FLASH + layout.save + 1}u\n'
            '#define ROOT {' + ','.join(map(str, root)) + '}\n')
        source = Path(__file__).resolve().with_suffix('.c')
        run([tool+'gcc', '-Os', '-mcpu=cortex-m4', '-mthumb', '-ffreestanding', '-fno-builtin',
             '-nostdlib', '-Wall', '-Werror', '-I.', f'-Wl,-Ttext={entry:#x},-e,task',
             *flags, str(source), '-o', 'relay.elf'], cwd=tmp, check=True)
        run([tool+'objcopy', '-O', 'binary', '-j', '.text', '-j', '.rodata', 'relay.elf', 'relay.bin'],
            cwd=tmp, check=True)
        listing = check_output([tool+'nm', '--defined-only', 'relay.elf'], cwd=tmp, text=True)
        symbols = {name: int(addr, 16)-FLASH for addr, kind, name in
                   (line.split() for line in listing.splitlines()) if kind == 'T'}
        code = (path / 'relay.bin').read_bytes()
        if hooks:
            run([tool+'objcopy', '-O', 'binary', '-j', '.extra', 'relay.elf', 'extra.bin'],
                cwd=tmp, check=True)
            if hooks.post + len(code) > layout.end:
                raise ValueError(f'POST slot overflow: {len(code)}')
            return code, symbols, (path / 'extra.bin').read_bytes()
        code = bytes.fromhex('704700bf') + code
    if layout.cloud + len(code) > layout.end:
        raise ValueError('relay exceeds cloud task slot')
    return code, symbols, b''


def build(stock, image, *, radio=DEFAULT_RADIO, activation=None):
    if radio not in RADIOS:
        raise ValueError('unsupported starting FC41D firmware')
    key = digest(stock)
    if key not in BINDINGS:
        raise ValueError('requires exact V230.7 or V232.2 stock MCU')
    layout = BINDINGS[key]
    root, _ = chain(image)
    hooks = HOOKS[key] if activation is not None else None
    target = BASIC if key == BASIC.sha256 else LOCAL
    region = reclaim.layout(target)
    code, symbols, payload = compile_relay(target, len(image), root, radio, hooks, activation, region.base)
    site = layout.version_query
    base = hooks.post if hooks else layout.cloud
    changes = [
        (USART1_VECTOR, pack('<I', FLASH + layout.irq + 1), pack('<I', FLASH + symbols['irq'] + 1)),
        (base, stock[base:base+len(code)], code),
    ]
    if hooks:
        # Keep the clock and original radio startup. Only retire HTTP report uploads.
        changes.append((hooks.post_call, _call(hooks.post_call, base), bytes.fromhex('00bf00bf')))
        changes.extend(reclaim.edits(stock, dict(local_json=True, reclaim_flash=True), payload))
        changes.append((0x79ac, bytes.fromhex('06488047'), _call(0x79ac, symbols['startup'])))
        rx = layout.irq + 0x1e
        changes.append((rx, _call(rx, hooks.receive), _call(rx, symbols['observe'])))
        for at in hooks.calls:
            changes.append((at, _call(at, hooks.task), _call(at, symbols['dispatch'])))
    else:
        # Dedicated mode stays in the radio power-up substate.
        changes.append((site, bytes.fromhex('4ff4fa711aa0'),
                        _call(site, symbols['task']) + bytes.fromhex('2ae0')))
    sites = layout.accounting + ((hooks.output_save,) if hooks else ())
    for at in sites:
        changes.append((at, _call(at, layout.save) + b'\0\x20', _call(at, symbols['account']) + b'\0\xbf'))
    result = apply(stock, changes)
    return result, dict(starting_radio=radio, stock_sha256=key, sha256=digest(result), ota_sha256=digest(image),
                        root=root.hex(), code_bytes=len(code)+len(payload),
                        on_demand=bool(hooks), slot_bytes=layout.end-base+(reclaim.CAPACITY if hooks else 0))
