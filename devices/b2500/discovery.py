"""Compose bounded V232 discovery sections into the local JSON recipe."""
from pathlib import Path
import ipaddress
import json

from core.bundles import digest
from . import balance, local_json, sensors

NATIVE = Path(__file__).with_name('native')
SECTIONS_SHA = '5308565ff3171e90d77adadfe9335f77b764502444ccd9ef315d4766a9bfea60'
CONTROLS_SHA = '08fe9a3571338865adadbd39b141915d5f2e08108936925ccecbe3e6e4bcb988'
ADAPTIVE_SHA = 'f13153274e4fa92948e14dd674d684e1f9901dae92906e9d77880fff821e52c1'
DETAIL_SHA = '67e16ace1338a80ed29d2e8498ee472b81a44e14fceb8225582c7963b2b705ec'
LIVE_SHA = 'c3e536ad7b8ce73d0f13326fbec427428e7bd4a5ccf5f3d702e4df5c23315dba'
KEYS = {'mqtt_controls', 'mqtt_discovery', 'mqtt_publish_interval_s'}
QUIET_BASE = 0x2EF4C


def entity_count(options):
    if options.get('live_grid'):
        return 58
    if options.get('balance_detail'):
        return 56
    if 'balance_alert_mv' in options:
        return 52
    return 35 if options.get('mqtt_controls') else 29


def observation_seconds(options):
    # The accounting guard can defer the final announcements into a fifth cycle.
    cycles = 4 if 'balance_alert_mv' in options else 3
    if options.get('balance_detail') or options.get('quiet_discovery'):
        cycles = 5
    return 35 + cycles * options.get('mqtt_publish_interval_s', 10)


def entry(options):
    if not options.get('quiet_discovery'):
        return 0x2F940
    if options.get('live_grid'):
        return 0x2EFD8
    return 0x2EFC0 if options.get('balance_detail') else QUIET_BASE


def local_broker(host):
    if not isinstance(host, str):
        return False
    if host.lower().endswith(('.home.arpa', '.test')):
        return True
    try:
        addr = ipaddress.IPv4Address(host)
    except ValueError:
        return False
    return any(addr in ipaddress.ip_network(network)
               for network in ('192.168.0.0/16', '172.16.0.0/12', '10.0.0.0/8'))


def sections(controls=False, extended=False, detail=False, live=False):
    if live:
        name, expected = 'live_control', LIVE_SHA
    elif detail:
        name, expected = 'cell_diagnostics', DETAIL_SHA
    elif extended:
        name, expected = 'adaptive', ADAPTIVE_SHA
    elif controls:
        name, expected = 'controls', CONTROLS_SHA
    else:
        name, expected = 'discovery', SECTIONS_SHA
    raw = (NATIVE / f'{name}.json').read_bytes()
    if digest(raw) != expected:
        raise ValueError('unrecognized discovery build')
    data = json.loads(raw)
    for name in data['sources']:
        if digest((NATIVE / name).read_bytes()) != data['sources'][name]:
            raise ValueError('discovery source and bundled sections differ')
    return {name: bytes.fromhex(value) for name, value in data['sections'].items()}


def edits(image, options):
    if (options.get('mqtt_discovery') is not True or options.get('local_json') is not True
            or options.get('mqtt_topic_root') != 'marsforge' or options.get('http_domain') != 'home.arpa'
            or not local_broker(options.get('mqtt_host'))):
        raise ValueError('use V232 discovery recipe with a LAN broker and home.arpa clock')
    period = options.get('mqtt_publish_interval_s', 10)
    if type(period) is not int or not 10 <= period <= 30:
        raise ValueError('mqtt_publish_interval_s requires 10..30 seconds')
    controls = options.get('mqtt_controls', False)
    if 'mqtt_controls' in options and controls is not True:
        raise ValueError('mqtt_controls requires true')
    code = sections(controls, 'balance_alert_mv' in options, options.get('balance_detail'), options.get('live_grid'))
    if controls:
        # Skip only the now-unused varargs preparation for local=1. The
        # destination, literal pool, sprintf and continuation stay in place.
        if digest(image[0x1486C:0x14C48]) != '858c3b4068fd00ae89121877c8fb84016c9ab5a91bb81564190e0c0cf27c691d':
            raise ValueError('unexpected POST argument code')
        if len(code['render']) > 226 or len(code['settings']) > 610:
            raise ValueError('controls overlap stock code')
        yield 0x1486C, image[0x1486C:0x14952], bytes.fromhex('e7e1 00bf') + code['render'].ljust(226, b'\0')
        yield 0x149DC, image[0x149DC:0x14C3E], code['settings'].ljust(610, b'\0')
    # Reserve the last nine bytes of the 1 KiB formatter buffer. The stock
    # MQTT setup clears the full buffer, restarting the schedule on reconnect.
    yield 0x1B56A, bytes.fromhex('4ff48061'), bytes.fromhex('40f2f731')
    yield 0xEDBA, bytes.fromhex('0bf073ff'), balance._call(0xEDBA, entry(options))

    # Replace the two shortened JSON format tails without overlapping edits.
    for offset, old, fmt in local_json.edits(image):
        start, data = ((0x2F284, code['config']) if offset == 0x2F180
                       else (0x2F728, code['commands']))
        slot = start - offset
        if slot <= fmt.index(0) or slot + len(data) > len(old):
            raise ValueError('discovery format collision')
        result = bytearray(fmt)
        result[slot:slot + len(data)] = data
        if start == 0x2F728:
            pos = 0x2F7A8 - offset
            if (start + len(data) > local_json.GATE_OFFSET or pos + 2 > len(old)
                    or local_json.GATE_OFFSET + len(local_json.CLOCK_GATE) > offset + pos):
                raise ValueError('discovery interval collision')
            result[pos:pos+2] = ((period * 1000 + 8) // 16).to_bytes(2, 'little')
        yield offset, old, bytes(result)

    # The electrical hook now supplies its own format. Its old format and
    # alignment bytes fit both PC-relative routines after relinking.
    old = image[0x2F4E8:0x2F5AC]
    if digest(old) != '7db498d3c1ee5f4e4926f7309d16be23da5da99a49924bdbaa08801e9df88432':
        raise ValueError('unexpected electrical slot')
    yield from sensors.edits(image, True, 0x2F4E8)
    yield from balance.edits(image, True, 0x2F568)

    # Both stock callers measure the formatted body with strlen. Keep the
    # clock and client code intact but replace the vendor data form.
    old = image[0x2F938:0x2FBAC]
    if (digest(old) != 'a9bfe127b127895f6d6a583dfb852ca756a4c5017074fafe996bf3aa0803a8e4'
            or len(code['task']) > 620):
        raise ValueError('unexpected cloud form slot')
    yield 0x2F938, old, b'local=1\0' + code['task'].ljust(620, b'\0')
    table = code['table']
    base = 0x2FE30 if controls else 0x2FE60
    if base + len(table) > len(image):
        raise ValueError('sensor table too large')
    yield base, b'\xff' * len(table), table


CONTROL_FIELDS = {
    30: ('fktc', 'cd=38,fktc='),
    31: ('cs', 'cd=17,md='),
    32: ('md', 'cd=18,md='),
    33: ('tc_dis', 'cd=31,touchuan_disa='),
    34: ('do', 'cd=19,md='),
}


GRID_NUMBERS = {
    56: (86, 'cd=90,i=', 100),
    57: (87, 'cd=90,d=', 15),
}


def check_control(item, ident, key):
    if key in GRID_NUMBERS:
        index, prefix, maximum = GRID_NUMBERS[key]
    else:
        field, prefix = CONTROL_FIELDS[key]
        index, maximum = local_json.RUNTIME.index(field) + 1, 100
    if (item.get('cmd_t') != f'marsforge/HMA-1/App/{ident}/ctrl'
            or item.get('stat_t') != f'mf/{ident}/1'
            or item.get('val_tpl') != '{{value_json[' + str(index) + ']}}'
            or item.get('ret', False) is not False or item.get('opt', False) is not False):
        raise ValueError('invalid command or readback')
    if key == 34 or key in GRID_NUMBERS:
        if (item.get('cmd_tpl') != prefix + '{{value|int}}'
                or (item.get('min'), item.get('max')) != (0, maximum)
                or (key in GRID_NUMBERS and item.get('unit_of_meas') != 'W')):
            raise ValueError('invalid number control')
    else:
        if key == 33 and item.get('en') is not False:
            raise ValueError('export must be disabled by default')
        for action, value in [('on', int(key != 33)), ('off', int(key == 33))]:
            if item.get('pl_' + action) != prefix + str(value) or item.get('stat_' + action) != str(value):
                raise ValueError('invalid switch polarity')


def audit(events, ident, interval, controls=False, extended=False, detail=False, live=False):
    """Check actual radio publications, including retain flags and timing."""
    import re
    from .monitor import decode
    if live:
        controls = extended = detail = True
    configs = {}
    frames = {1: [], 13: [], 16: []}
    first = {}
    for t, topic, payload, retained in events:
        if topic.startswith('homeassistant/'):
            item = json.loads(payload)
            match = re.fullmatch(r'homeassistant/(sensor|switch|number)/' + re.escape(ident) + r'/([0-9]+)/config', topic)
            if not retained or not match or item.get('uniq_id') != f'mf_{ident}_{match[2]}':
                raise ValueError('invalid discovery identity or retention')
            key = int(match[2])
            if item.get('dev', {}).get('ids') != ['mf_' + ident]:
                raise ValueError('device mismatch')
            if (controls and key in CONTROL_FIELDS) or (live and key in GRID_NUMBERS):
                if match[1] != ('number' if key == 34 or key in GRID_NUMBERS else 'switch'):
                    raise ValueError('incorrect control type')
                check_control(item, ident, key)
            elif match[1] != 'sensor' or item.get('exp_aft') != 90 or 'cmd_t' in item:
                raise ValueError('sensor or expiry mismatch')
            configs[key] = item
        elif topic.startswith('mf/'):
            row = json.loads(payload)
            if (retained or not isinstance(row, list) or not row or row[0] not in frames
                    or topic != f'mf/{ident}/{row[0]}'):
                raise ValueError('unexpected state frame')
            group, values = decode(payload)
            if live and group == 'runtime' and values.get('forge_version') != 6:
                raise ValueError('missing live policy readback')
            frames[row[0]].append(t)
            first.setdefault(group, (payload, values))
    count = 58 if live else 56 if detail else 52 if extended else 35 if controls else 29
    if extended:
        for index in range(35, 39):
            item = configs.get(index, {})
            if (item.get('stat_t') != f'mf/{ident}/13'
                    or item.get('val_tpl') != "{{value_json[" + str(index+16) + "]|default('unknown')}}"):
                raise ValueError('missing or misdirected balancing telemetry')
        for index, field in enumerate((40,41,42,54,45,46,77,81,85,86,87,88,89), 39):
            item = configs.get(index, {})
            if (item.get('stat_t') != f'mf/{ident}/1'
                    or item.get('val_tpl') != "{{value_json[" + str(field) + "]|default('unknown')}}"):
                raise ValueError('missing or misdirected regulation telemetry')
    if detail:
        for index in range(52, 56):
            item = configs.get(index, {})
            if (item.get('stat_t') != f'mf/{ident}/13'
                    or item.get('val_tpl') != "{{value_json[" + str(index+3) + "]|default('unknown')}}"):
                raise ValueError('missing or misdirected cell details')
    if set(configs) != set(range(count)) or len({c['name'] for c in configs.values()}) != count:
        raise ValueError('missing or duplicate sensor')
    for item in configs.values():
        topic = item['stat_t']
        if topic not in {f'mf/{ident}/{i}' for i in frames}:
            raise ValueError('discovery has no matching state topic')
    for times in frames.values():
        # A deferred slot can reclaim up to 450 ms on the next cycle.
        # Keep the 100 ms acquisition allowance, and reject sustained early
        # drift even when individual gaps are within the catch-up budget.
        early = 0.55 if extended else 0.1
        if (len(times) < 3 or any(not interval-early <= b-a <= interval+5 for a, b in zip(times, times[1:]))
                or (extended and any(t-times[0] < i*interval-early for i, t in enumerate(times)))):
            raise ValueError('missing or mistimed autonomous state')
    return first, dict(retained_configs=len(configs), expiry_seconds=90,
                       states_s={str(k): v for k, v in frames.items()}, polling=False)
