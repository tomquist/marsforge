"""Compose bounded native discovery sections into the local JSON recipe."""
from pathlib import Path
import ipaddress
import json

from core.bundles import digest
from .profile.targets import BASIC, LOCAL
from . import balance, local_json, sensors

NATIVE = Path(__file__).with_name('native')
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


# First argument store through the end of the POST formatter call.
POST_ARGUMENTS = {
    BASIC.sha256: (0x14620, '200d9b83274012712742997382e98255d70e00b70ae2f51090626fe428ddb93c'),
    LOCAL.sha256: (0x1486C, '858c3b4068fd00ae89121877c8fb84016c9ab5a91bb81564190e0c0cf27c691d'),
}


def table_slot(target, controls):
    if not controls:
        return 0x2FE60, 0x30000
    # Compact control builds keep display strings alongside the sensor
    # table. The local MQTT command begins at the next slot boundary.
    if target is BASIC:
        return 0x2FC00, target.communications.mqtt_command
    return 0x2FE30, 0x30000


def variant(controls=False, extended=False, detail=False, live=False):
    if live:
        name = 'live_control'
    elif detail:
        name = 'cell_diagnostics'
    elif extended:
        name = 'adaptive'
    elif controls:
        name = 'controls'
    else:
        name = 'discovery'
    return name


def sections(controls=False, extended=False, detail=False, live=False, *, target=LOCAL):
    name = variant(controls, extended, detail, live)
    if not target.native_mqtt:
        raise ValueError('no reviewed native MQTT binding')
    binding = target.binding
    if name not in binding.hashes:
        raise ValueError(f'unsupported discovery variant for {target.name}')
    raw = (NATIVE / 'objects' / binding.name / f'{name}.json').read_bytes()
    if digest(raw) != binding.hashes.get(name):
        raise ValueError('unrecognized discovery build')
    data = json.loads(raw)
    if data['target'] != target.sha256:
        raise ValueError('native code linked for a different firmware')
    for name in data['sources']:
        if digest((NATIVE / name).read_bytes()) != data['sources'][name]:
            raise ValueError('discovery source and bundled sections differ')
    return {name: bytes.fromhex(value) for name, value in data['sections'].items()}


def edits(image, options, *, target=LOCAL):
    if not target.native_mqtt or digest(image) != target.sha256:
        raise ValueError('discovery hooks do not match stock image')
    layout = target.binding.telemetry
    if (options.get('mqtt_discovery') is not True or options.get('local_json') is not True
            or options.get('mqtt_topic_root') != 'marsforge' or options.get('http_domain') != 'home.arpa'
            or not local_broker(options.get('mqtt_host'))):
        raise ValueError('use discovery recipe with a LAN broker and home.arpa clock')
    period = options.get('mqtt_publish_interval_s', 10)
    if type(period) is not int or not 10 <= period <= 30:
        raise ValueError('mqtt_publish_interval_s requires 10..30 seconds')
    controls = options.get('mqtt_controls', False)
    if 'mqtt_controls' in options and controls is not True:
        raise ValueError('mqtt_controls requires true')
    code = sections(controls, 'balance_alert_mv' in options, options.get('balance_detail'), options.get('live_grid'), target=target)
    if controls:
        # Skip only the now-unused varargs preparation for local=1. The
        # destination, literal pool, sprintf and continuation stay in place.
        start, expected = POST_ARGUMENTS[target.sha256]
        if digest(image[start:start+0x3DC]) != expected:
            raise ValueError('unexpected POST argument code')
        if len(code['render']) > 226 or len(code['settings']) > 610:
            raise ValueError('controls overlap stock code')
        settings = start + 0x170
        yield start, image[start:start+230], bytes.fromhex('e7e1 00bf') + code['render'].ljust(226, b'\0')
        yield settings, image[settings:settings+610], code['settings'].ljust(610, b'\0')
    # Reserve the last nine bytes of the 1 KiB formatter buffer. The stock
    # MQTT setup clears the full buffer, restarting the schedule on reconnect.
    yield layout.buffer_limit, bytes.fromhex('4ff48061'), bytes.fromhex('40f2f731')
    site = layout.mqtt_call
    destination = entry(options) if options.get('quiet_discovery') else layout.upload_format + 8
    if layout.guard_slot is not None:
        from .composition import quiet_dispatch
        guard = quiet_dispatch(layout)
        destination = layout.guard_slot
        yield destination, b'\xff' * len(guard), guard
    yield site, balance._call(site, layout.mqtt_task), balance._call(site, destination)

    # Replace the two shortened JSON format tails without overlapping edits.
    for offset, old, fmt in local_json.edits(image, layout):
        start, data = ((layout.runtime_format + 0x104, code['config']) if offset == layout.runtime_format
                       else (layout.cells_format + 0x98, code['commands']))
        slot = start - offset
        if slot <= fmt.index(0) or slot + len(data) > len(old):
            raise ValueError('discovery format collision')
        result = bytearray(fmt)
        result[slot:slot + len(data)] = data
        if start == layout.cells_format + 0x98:
            pos = layout.gate + 24 - offset
            if (start + len(data) > layout.gate or pos + 2 > len(old)
                    or layout.gate + len(local_json.CLOCK_GATE) > offset + pos):
                raise ValueError('discovery interval collision')
            result[pos:pos+2] = ((period * 1000 + 8) // 16).to_bytes(2, 'little')
        yield offset, old, bytes(result)

    # The electrical hook now supplies its own format. Its old format and
    # alignment bytes fit both PC-relative routines after relinking.
    old = image[layout.electrical_format:layout.electrical_format+196]
    if digest(old) != '7db498d3c1ee5f4e4926f7309d16be23da5da99a49924bdbaa08801e9df88432':
        raise ValueError('unexpected electrical slot')
    yield from sensors.edits(image, True, layout.electrical_format, layout=layout)
    yield from balance.edits(image, True, layout.electrical_format + 128, layout=layout)

    # Both stock callers measure the formatted body with strlen. Keep the
    # clock and client code intact but replace the vendor data form.
    old = image[layout.upload_format:target.communications.urls[-1]]
    if (digest(old) != 'a9bfe127b127895f6d6a583dfb852ca756a4c5017074fafe996bf3aa0803a8e4'
            or len(code['task']) > 620):
        raise ValueError('unexpected cloud form slot')
    yield layout.upload_format, old, b'local=1\0' + code['task'].ljust(620, b'\0')
    table = code['table']
    base, limit = table_slot(target, controls)
    if base + len(table) > limit:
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
        # All variants use the same LAST update in native/discovery.c.
        # Bound cumulative catch-up from every report, including late ones.
        if len(times) < 3:
            raise ValueError('missing or mistimed autonomous state')
        deadline = times[0]
        for previous, current in zip(times, times[1:]):
            deadline += interval
            if current < deadline - 0.55 or current - previous > interval + 5:
                raise ValueError('missing or mistimed autonomous state')
            deadline = max(deadline, current)
    return first, dict(retained_configs=len(configs), expiry_seconds=90,
                       states_s={str(k): v for k, v in frames.items()}, polling=False)
