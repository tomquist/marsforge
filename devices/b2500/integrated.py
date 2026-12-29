"""Integrated HMA-1 application within the original distribution."""
import gzip
import re
from pathlib import Path
from struct import pack
from subprocess import check_output, run
from tempfile import TemporaryDirectory

from core.bundles import digest
from . import build as firmware, relay, compact
from .balance import _call
from .profile.targets import TARGETS, BASIC, LOCAL
from .relay import FLASH, USART1_VECTOR
from .web import ROOT, NATIVE

BASE = 0x30000
LIMIT = 0x32800  # Legacy emulator transfers only
PAGE_SPLIT = 1600
COMMAND = {BASIC.sha256: 0x18b24, LOCAL.sha256: 0x18d70}


def transfer_image(image):
    """Cover every extra page, including erased padding, on install AND restore."""
    if not BASE <= len(image) <= LIMIT:
        raise ValueError('unexpected integrated image size')
    out = bytearray(image.ljust(LIMIT, b'\xff'))
    out[0x7000:0x7004] = pack('<I', LIMIT-0x7800)
    out[0x7004:0x7008] = firmware.checksum(out)
    return bytes(out)


def simulate_ota(stock, candidate, *, resident=None):
    """Run the actual BLE loader in strict Marsemu, preserving flash across legs."""
    from . import ota, differential
    if digest(stock) not in COMMAND or candidate[:ota.HEADER] != stock[:ota.HEADER]:
        raise ValueError('unsupported stock or changed bootloader')
    # Validate the target distribution separately from the device's starting
    # image. An application update never transfers the packaged loader.
    if resident is None:
        resident = stock
    if digest(resident) not in COMMAND:
        raise ValueError('unsupported resident firmware')
    ota.package(resident)
    extended = len(candidate) == LIMIT
    if not extended and len(candidate) != BASE:
        raise ValueError("unexpected integrated image size")
    # Older experimental images left credentials beyond the stock transfer.
    # Only their rollback needs extra erased pages.
    if extended and resident != stock:
        raise ValueError('legacy transfer requires the original resident image')
    rollback = transfer_image(resident) if extended else resident
    installed, install = ota._simulate('install', resident, candidate, strict=True, extended=extended)
    restored, restore = ota._simulate('restore', installed, rollback, strict=True, extended=extended)
    extra = len(rollback)-BASE
    if restored[:BASE] != resident or restored[BASE:BASE+extra] != b'\xff' * extra:
        raise ValueError('incomplete stock restore or residual extension')
    return dict(marsemu=differential.revision(), install=install, restore=restore,
                restored_sha256=digest(restored[:BASE]), erased_bytes=extra)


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
    if options.keys() & firmware.routing.KEYS:
        raise ValueError('the combined web and relay build uses the same model table as power routing')
    base, manifest = firmware.build(stock, options)
    parser = COMMAND[key]
    if base[parser:parser+8] != bytes.fromhex('70b590b005460c46'):
        raise ValueError('unexpected MQTT command handler')
    root, _ = relay.chain(image)
    target = TARGETS[key]
    hooks, layout = relay.HOOKS[key], relay.BINDINGS[key]
    bindings = NATIVE / 'bindings' / target.binding.name
    data = gzip.compress(page(), compresslevel=9, mtime=0)
    if not PAGE_SPLIT < len(data) <= 3700:
        raise ValueError('dashboard does not fit the two page fragments')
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
#define FIRST {PAGE_SPLIT}
extern const char PAGE_A[], PAGE_B[];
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
    slots, redirects = compact.layout(base, target)
    if options.get('accounting_retry'):
        # The optional retry routine already owns the first 56 bytes.
        slots = [(at+56, n-56) if at == 0x14810 else (at,n) for at,n in slots]
    sections, addr = _link(web, plan, bindings, script, slots, data)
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
    changes.extend(redirects)
    changes.extend((at, base[at:at+len(blob)], blob) for at,blob in sections)
    result = firmware.apply(base, changes)
    # Require the ordinary stock OTA validator, even for simulator builds.
    from . import ota
    ota.package(result)
    if len(result) != len(stock) or result[:ota.HEADER] != stock[:ota.HEADER]:
        raise ValueError('unexpected image length or loader change')
    used = sum(len(blob) for _,blob in sections)
    return result, dict(scope='Marsemu only', stock_sha256=key, sha256=digest(result),
                        adaptive_sha256=digest(base), starting_radio=radio, ota_sha256=digest(image),
                        loader_sha256=digest(stock[:ota.HEADER]), requires_loader_match=False,
                        extension_bytes=0, reclaimed_bytes=sum(n for _,n in slots), payload_bytes=used,
                        transfer_bytes=len(result), html_gzip=len(data), options=options)


def _link(web, plan, bindings, script, slots, data):
    """Compile the two UART users separately with one named interrupt entry."""
    tool = 'arm-none-eabi-'
    with TemporaryDirectory() as tmp:
        path = Path(tmp)
        for name, text in [('web.h',web), ('plan.h',plan)]:
            (path/name).write_text(text)
        flags = ['-Os','-ffunction-sections','-fdata-sections','-mcpu=cortex-m4','-mthumb','-ffreestanding','-fno-builtin',
                 '-nostdlib','-Wall','-Werror','-I.','-I'+str(bindings.parent)]
        rename = ['-D'+s+'=web_'+s for s in ('irq','dispatch','startup','account','observe')]
        run([tool+'gcc', *flags, *rename, '-c', str(NATIVE/'web.c')], cwd=tmp, check=True)
        run([tool+'gcc', *flags, '-c', str(ROOT/'relay.c')], cwd=tmp, check=True)
        parts = []
        for obj in ('web.o','relay.o'):
            table = check_output([tool+'objdump','-h',obj],cwd=tmp,text=True)
            for name,size in re.findall(r'(?m)^ +[0-9]+ (\.\S+) +([0-9a-f]+)',table):
                if int(size,16) and name not in ('.comment','.ARM.attributes'):
                    parts.append((int(size,16),obj+'('+name+')'))
        # Keep the compressed page in two fragments, copied directly
        # to the HTTP packet by the existing firmware response loop.
        pages = {'PAGE_A': data[:PAGE_SPLIT], 'PAGE_B': data[PAGE_SPLIT:]}
        parts.extend((len(blob), name) for name, blob in pages.items())
        space = slots.copy()
        script += 'SECTIONS {\n'
        placed = []
        sections = []
        # Anchor the dispatcher first, then pack the remaining whole input
        # sections by descending size into the smallest suitable interval.
        for n,item in sorted(parts, key=lambda x: (x[1]=='web.o(.text.web_dispatch)',x), reverse=True):
            choices = [(size,at) for at,size in space if size>=n]
            if not choices:
                raise ValueError(f'no space for {item} {n}, remaining {space}')
            size,at = min(choices)
            space.remove((at,size))
            step = (n+3)&~3
            if size>step:
                space.append((at+step,size-step))
            if item in pages:
                script += f'{item} = {FLASH+at:#x};\n'
                sections.append((at,pages[item]))
            else:
                section = f'.part{len(placed)}'
                script += f'{section} {FLASH+at:#x} : {{ {item} }}\n'
                placed.append((section,at,n))
        script += '/DISCARD/ : { *(.comment) *(.ARM.attributes) } }'
        (path/'layout.ld').write_text(script)
        run([tool+'gcc', *flags, '-Tlayout.ld', 'web.o', 'relay.o', '-o', 'all.elf'], cwd=tmp, check=True)
        table = check_output([tool+'objdump','-h','all.elf'], cwd=tmp, text=True)
        # GNU ld can shrink merged string sections. It must not move or
        # expand any section, nor introduce an unallocated output section.
        linked = {(name, int(addr,16)-FLASH): int(size,16) for name,size,addr in
                  re.findall(r'(?m)^ +[0-9]+ (\.\S+) +([0-9a-f]+) +([0-9a-f]+)',table)
                  if int(size,16)}
        if len(placed) != len(linked) or any(
                not 0 < linked.get((name, at), 0) <= size for name, at, size in placed):
            raise ValueError('unexpected linked sections or alignment')
        run([tool+'objcopy','-O','binary','all.elf','payload'], cwd=tmp, check=True)
        payload = (path/'payload').read_bytes()
        first = min(a for _,a,_ in placed)
        if len(payload) != max(a+n for _,a,n in placed)-first:
            raise ValueError('unexpected linked image size')
        for _,a,n in placed:
            sections.append((a,payload[a-first:a-first+n]))
        listing = check_output([tool+'nm','--defined-only','all.elf'], cwd=tmp, text=True)
    addr = {}
    for line in listing.splitlines():
        value, kind, name = line.split()
        offset = int(value,16) - FLASH
        # Absolute bindings include the stock helpers and both dashboard
        # fragments. None may silently bind to a loader or header address.
        if not 0x7800 <= offset < BASE:
            raise ValueError(f'linked symbol outside the application: {name}')
        if kind == 'T':
            addr[name] = offset
    return sections, addr
