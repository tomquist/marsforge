"""Marsemu-only extended B2500 image. Never truncate for stock OTA."""
import gzip
import re
from pathlib import Path
from struct import pack
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from core.bundles import digest
from . import build as firmware, relay
from .balance import _call
from .profile.targets import TARGETS, BASIC, LOCAL
from .relay import FLASH, USART1_VECTOR
from .web import ROOT, NATIVE

BASE = 0x30000
LIMIT = 0x32800
COMMAND = {BASIC.sha256: 0x18b24, LOCAL.sha256: 0x18d70}


def transfer_image(image):
    """Cover every extra page, including erased padding, on install AND restore."""
    if not BASE <= len(image) <= LIMIT:
        raise ValueError('unexpected integrated image size')
    out = bytearray(image.ljust(LIMIT, b'\xff'))
    out[0x7000:0x7004] = pack('<I', LIMIT-0x7800)
    out[0x7004:0x7008] = firmware.checksum(out)
    return bytes(out)


def simulate_ota(stock, candidate):
    """Run the actual BLE loader in strict Marsemu, preserving flash across legs."""
    from . import ota, differential
    if digest(stock) not in COMMAND or candidate[:ota.HEADER] != stock[:ota.HEADER]:
        raise ValueError('unsupported stock or changed bootloader')
    ota.package(stock)
    installed, install = ota._simulate('install', stock, candidate, strict=True, extended=True)
    # A stock-length transfer leaves embedded credentials in the extra pages.
    restored, restore = ota._simulate('restore', installed, transfer_image(stock),
                                     strict=True, extended=True)
    if restored[:BASE] != stock or restored[BASE:LIMIT] != b'\xff' * (LIMIT-BASE):
        raise ValueError('incomplete stock restore or residual extension')
    return dict(marsemu=differential.revision(), install=install, restore=restore,
                restored_sha256=digest(restored[:BASE]), erased_bytes=LIMIT-BASE)


def page():
    html = (ROOT/'web.html').read_text()
    controls = (NATIVE/'settings.html').read_text()
    # Reuse the standalone layout and measurement renderer verbatim.
    layout, script = html.split('<script>')
    start = script.index('b.textContent=')
    end = script.index(' }catch{', start)
    content, logic = controls.split('<script>')
    body, footer = layout.split('<footer')
    return (body + content + '<footer' + footer + '<script>' +
            logic.replace('/* measurements */', script[start:end])).encode()


def build(stock, image, *, radio, activation, token, options):
    key = digest(stock)
    if key not in COMMAND or len(stock) != BASE or radio not in relay.RADIOS:
        raise ValueError('requires exact supported HMA-1 and starting radio')
    if not isinstance(token, bytes) or len(token) != 16 or token == activation:
        raise ValueError('use separate 16-byte web and relay keys')
    trigger = relay.trigger(activation).decode()
    required = ('mqtt_discovery', 'mqtt_controls', 'reclaim_flash')
    if (not isinstance(options, dict) or not all(options.get(k) is True for k in required)
            or not options.get('grid_import_w')):
        raise ValueError('requires adaptive discovery and writable controls')
    base, manifest = firmware.build(stock, options)
    parser = COMMAND[key]
    if base[parser:parser+8] != bytes.fromhex('70b590b005460c46'):
        raise ValueError('unexpected MQTT command handler')
    root, _ = relay.chain(image)
    target = TARGETS[key]
    hooks, layout = relay.HOOKS[key], relay.BINDINGS[key]
    bindings = NATIVE / 'bindings' / target.binding.name
    data = gzip.compress(page(), compresslevel=9, mtime=0)
    if len(data) > 3700:
        raise ValueError('dashboard exceeds HTTP buffer')
    common = f"""#define INTEGRATED
#define ACCOUNT ((volatile uint8_t *){target.binding.telemetry.accounting}u)
#define REGISTRATION_PAUSE_MS {800 if hooks.registration_pause_ms else 0}
#define SAVE {FLASH+layout.save+1}u
"""
    web = common + f"""#include "{bindings.name}.h"
{"#define QUERY_CHECK" if key == BASIC.sha256 else ""}
#define TX_WINDOW {500 if key == BASIC.sha256 else 680}
#define CHECK_COUNT {8 if key == BASIC.sha256 else 5}
#define TOKEN "{token.hex()}"
#define PACKET_SIZE 3900
#define SIZE_HTML {len(data)}
#define FIRST SIZE_HTML
#define PAGE_A ((const char *){FLASH+BASE}u)
#define PAGE_B PAGE_A
"""
    plan = common + f"""#define ON_DEMAND
#define RAM 0x20015000u
#define RADIO_RAM {hooks.state}u
#define AT_TIMER (*(volatile uint16_t *){target.binding.telemetry.at_timer}u)
#define RADIO_VERSION "{relay.RADIOS[radio]}"
#define TOTAL {len(image)}u
#define ROOT {{{','.join(map(str, root))}}}
#define TRIGGER "{trigger}"
extern void stock_irq(void), stock_byte(unsigned);
extern void web_startup(void), web_irq(void), web_dispatch(void), web_observe(unsigned);
extern unsigned web_account(unsigned);
"""
    telemetry = target.binding.telemetry
    discovery = telemetry.guard_slot or telemetry.upload_format + 8
    symbols = dict(discovery_task=discovery+1, system_init=hooks.system_init, stock_task=hooks.task+1,
                   stock_irq=layout.irq+1, stock_byte=hooks.receive+1, command=parser+1)
    script = bindings.with_suffix('.ld.S').read_text().split('SECTIONS')[0].replace('ENTRY(task)', 'ENTRY(dispatch)')
    script += ''.join(f'{name} = {FLASH+addr:#x};\n' for name, addr in symbols.items())
    start = BASE + ((len(data)+3) & ~3)
    script += f"""SECTIONS {{
 .payload {FLASH+start:#x} : {{ *(.text*) *(.tail) *(.extra) *(.rodata*) }}
 /DISCARD/ : {{ *(.comment) *(.ARM.attributes) }}
}}"""
    payload, addr = _link(web, plan, bindings, script)
    if not payload or start + len(payload) > LIMIT:
        raise ValueError('extension exceeds emulator reservation')
    rx = layout.irq+0x1e
    changes = [
        (USART1_VECTOR, pack('<I', FLASH+layout.irq+1), pack('<I', FLASH+addr['irq']+1)),
        (0x79ac, bytes.fromhex('06488047'), _call(0x79ac, addr['startup'])),
        (rx, _call(rx,hooks.receive), _call(rx,addr['observe'])),
        (hooks.post_call, _call(hooks.post_call,hooks.post), bytes.fromhex('00bf00bf')),
    ]
    # Keep the shared transaction gate but use the stock five-second
    # startup delay so CT pairing gets its first two polls.
    changes.append((telemetry.clock_call-4, b'\x03\x21', b'\x05\x21'))
    if key == BASIC.sha256:
        # Keep the original UART time budget on solicited replies only.
        for site, dest, name in [(0x1b386, 0x1b604, 'runtime'), (0x1b432, 0x1ad2c, 'cells'),
                                 (0x1b416, 0x1b19c, 'electrical')]:
            changes.append((site, _call(site, dest), _call(site, addr['reply_'+name])))
    else:
        # Both dispatcher branches test the same TX timer. MOV.W r1,
        # #500 becomes #680. schedule() compensates non-cell traffic.
        for site in (0xecdc, 0xed66):
            changes.append((site, bytes.fromhex("4ff4fa71"), bytes.fromhex("4ff42a71")))
    # The stock FC41D parses commas in JSON strings as AT separators.
    # A space terminates the stock numeric command and still lets the
    # handler find the named argument. Keep all other JSON bytes intact.
    fields = list(re.finditer(rb'cd=(?:17|18|19|31|38),(?=md=|fktc=|touchuan_disa=)',base))
    if len(fields) != 9:
        raise ValueError('unexpected discovery control templates')
    changes.extend((m.end()-1, b',', b' ') for m in fields)
    site = telemetry.mqtt_call
    changes.append((site,_call(site,discovery),_call(site,addr['schedule'])))
    for site in hooks.calls:
        changes.append((site,_call(site,hooks.task),_call(site,addr['dispatch'])))
    # The adaptive recipe may have installed its own accounting guard.
    # Check stock as well as the known guard sites before replacing it.
    for site in (*layout.accounting, hooks.output_save):
        if stock[site:site+6] != _call(site, layout.save) + b'\0\x20':
            raise ValueError('unexpected stock accounting call')
        if not any(int(e['offset'],16)==site and e['size']==6 for e in manifest['edits']):
            if base[site:site+6] != _call(site,layout.save)+b'\0\x20':
                raise ValueError('unexpected accounting call')
        changes.append((site,base[site:site+6],_call(site,addr['account'])+b'\0\xbf'))
    app = firmware.apply(base, changes)
    result = app + data.ljust(start-BASE,b'\xff') + payload
    used = len(result)-BASE
    result = transfer_image(result)
    return result, dict(scope='Marsemu only', stock_sha256=key, sha256=digest(result),
                        adaptive_sha256=digest(base), starting_radio=radio, ota_sha256=digest(image),
                        extension_bytes=used, transfer_bytes=len(result), html_gzip=len(data), options=options)



def _link(web, plan, bindings, script):
    """Compile the two UART users separately with one named interrupt entry."""
    tool = 'arm-none-eabi-'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        for name, text in [('web.h',web), ('plan.h',plan), ('layout.ld',script)]:
            (path/name).write_text(text)
        flags = ['-Os','-mcpu=cortex-m4','-mthumb','-ffreestanding','-fno-builtin',
                 '-nostdlib','-Wall','-Werror','-I.','-I'+str(bindings.parent)]
        rename = ['-D'+s+'=web_'+s for s in ('irq','dispatch','startup','account','observe')]
        run([tool+'gcc', *flags, *rename, '-c', str(NATIVE/'web.c')], cwd=tmp, check=True)
        run([tool+'gcc', *flags, '-Tlayout.ld', 'web.o', str(ROOT/'relay.c'), '-o', 'all.elf'], cwd=tmp, check=True)
        run([tool+'objcopy','-O','binary','-j','.payload','all.elf','payload'], cwd=tmp, check=True)
        payload = (path/'payload').read_bytes()
        listing = check_output([tool+'nm','--defined-only','all.elf'], cwd=tmp, text=True)
    addr = {name:int(a,16)-FLASH for a, kind, name in (line.split() for line in listing.splitlines()) if kind=='T'}
    return payload, addr
