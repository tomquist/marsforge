"""Build the standalone, read-only HMA-1 HTTP firmware."""
import gzip
from pathlib import Path
from struct import pack
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from core.bundles import digest
from .balance import _call
from .build import apply
from .profile.targets import TARGETS
from .relay import FLASH, USART1_VECTOR, BINDINGS, HOOKS
from . import web_space

ROOT = Path(__file__).parent
NATIVE = ROOT / 'native'


def build(stock, token):
    if not isinstance(token, bytes) or len(token) != 16:
        raise ValueError('web key must be 16 random bytes')
    key = digest(stock)
    target = TARGETS.get(key)
    slots = web_space.layout(target)
    layout, hooks = BINDINGS[key], HOOKS[key]
    page = gzip.compress((ROOT/'web.html').read_bytes(), compresslevel=9, mtime=0)
    first = slots['packed'][1]
    if not first < len(page) <= min(2000, first + slots['format'][1]):
        raise ValueError('invalid web page size')
    sections = dict(packed=page[:first], format=page[first:])
    bindings = NATIVE / 'bindings' / target.binding.name
    header = f"""#include "{bindings.name}.h"
#define TOKEN "{token.hex()}"
#define PAGE_A ((const char *){FLASH+slots['packed'][0]}u)
#define PAGE_B ((const char *){FLASH+slots['format'][0]}u)
#define SIZE_HTML {len(page)}
#define FIRST {first}
#define ACCOUNT ((volatile uint8_t *){target.binding.telemetry.accounting}u)
#define REGISTRATION_PAUSE_MS {hooks.registration_pause_ms}
#define SAVE {FLASH+layout.save+1}u
"""
    symbols = dict(system_init=hooks.system_init, stock_task=hooks.task+1,
                   stock_irq=layout.irq+1, stock_byte=hooks.receive+1)
    script = bindings.with_suffix('.ld.S').read_text().split('SECTIONS')[0].replace('ENTRY(task)', 'ENTRY(dispatch)')
    script += ''.join(f'{name} = {FLASH+addr:#x};\n' for name, addr in symbols.items())
    script += f"""SECTIONS {{
 .tail {FLASH+slots["tail"][0]:#x} : {{ *(.tail) }}
 .post {FLASH+slots['post'][0]:#x} : {{ *(.text*) *(.rodata*) }}
}}"""
    tool = 'arm-none-eabi-'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        (path/'web.h').write_text(header)
        (path/'web.ld').write_text(script)
        run([tool+'gcc', '-Os', '-mcpu=cortex-m4', '-mthumb', '-ffreestanding', '-fno-builtin',
             '-nostdlib', '-Wall', '-Werror', '-I.', '-I'+str(bindings.parent), '-Tweb.ld',
             str(NATIVE/'web.c'), '-o', 'web.elf'], cwd=tmp, check=True)
        for name in ('post', 'tail'):
            run([tool+'objcopy', '-O', 'binary', '-j', '.'+name, 'web.elf', name], cwd=tmp, check=True)
            sections[name] = (path/name).read_bytes()
        listing = check_output([tool+'nm', '--defined-only', 'web.elf'], cwd=tmp, text=True)
        addr = {name: int(a,16)-FLASH for a, kind, name in
                (line.split() for line in listing.splitlines()) if kind == 'T'}
    sizes = {k: len(v) for k,v in sections.items()}
    for name, size in sizes.items():
        if size > slots[name][1]:
            raise ValueError(f'web slot overflow {name}: {sizes}')
    rx = layout.irq + 0x1e
    changes = list(web_space.edits(stock, sections))
    changes.extend([
        (USART1_VECTOR, pack('<I', FLASH+layout.irq+1), pack('<I', FLASH+addr['irq']+1)),
        (0x79ac, bytes.fromhex('06488047'), _call(0x79ac, addr['startup'])),
        (rx, _call(rx, hooks.receive), _call(rx, addr['observe'])),
    ])
    for site in hooks.calls:
        changes.append((site, _call(site, hooks.task), _call(site, addr['dispatch'])))
    for site in (*layout.accounting, hooks.output_save):
        changes.append((site, _call(site, layout.save)+b'\0\x20', _call(site, addr['account'])+b'\0\xbf'))
    image = apply(stock, changes)
    return image, dict(stock_sha256=key, sha256=digest(image), slots=sizes, html_gzip=len(page))
