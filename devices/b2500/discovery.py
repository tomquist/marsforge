"""Compose bounded V232 discovery sections into the local JSON recipe."""
from pathlib import Path
import ipaddress
import json

from core.bundles import digest
from . import balance, local_json, sensors

NATIVE = Path(__file__).with_name('native')
SECTIONS_SHA = '89d951e89f218556f80c067e3f5fba1c0c6e32e262d4d42ea7b9b21e3d9085ca'
KEYS = {'mqtt_discovery', 'mqtt_publish_interval_s'}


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


def sections():
    raw = (NATIVE / 'discovery.json').read_bytes()
    if digest(raw) != SECTIONS_SHA:
        raise ValueError('unrecognized discovery build')
    data = json.loads(raw)
    for name in ('discovery.c', 'discovery.ld'):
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
    code = sections()
    # Reserve the last nine bytes of the 1 KiB formatter buffer. The stock
    # MQTT setup clears the full buffer, restarting the schedule on reconnect.
    yield 0x1B56A, bytes.fromhex('4ff48061'), bytes.fromhex('40f2f731')
    yield 0xEDBA, bytes.fromhex('0bf073ff'), balance._call(0xEDBA, 0x2F940)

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
    if len(table) > 448:
        raise ValueError('sensor table too large')
    yield 0x2FE60, b'\xff' * len(table), table


def audit(events, ident, interval):
    """Check actual radio publications, including retain flags and timing."""
    import re
    from .monitor import decode
    configs = {}
    frames = {1: [], 13: [], 16: []}
    first = {}
    for t, topic, payload, retained in events:
        if topic.startswith('homeassistant/'):
            item = json.loads(payload)
            match = re.fullmatch(r'homeassistant/sensor/' + re.escape(ident) + r'/([0-9]+)/config', topic)
            if not retained or not match or item.get('uniq_id') != f'mf_{ident}_{match[1]}':
                raise ValueError('invalid discovery identity or retention')
            if item.get('dev', {}).get('ids') != ['mf_' + ident] or item.get('exp_aft') != 90:
                raise ValueError('device or expiry mismatch')
            configs[int(match[1])] = item
        elif topic.startswith('mf/'):
            row = json.loads(payload)
            if (retained or not isinstance(row, list) or not row or row[0] not in frames
                    or topic != f'mf/{ident}/{row[0]}'):
                raise ValueError('unexpected state frame')
            group, values = decode(payload)
            frames[row[0]].append(t)
            first.setdefault(group, (payload, values))
    if set(configs) != set(range(29)) or len({c['name'] for c in configs.values()}) != 29:
        raise ValueError('missing or duplicate sensor')
    for item in configs.values():
        topic = item['stat_t']
        if topic not in {f'mf/{ident}/{i}' for i in frames}:
            raise ValueError('discovery has no matching state topic')
    for times in frames.values():
        if len(times) < 3 or any(not interval-0.1 <= b-a <= interval+5 for a, b in zip(times, times[1:])):
            raise ValueError('missing or mistimed autonomous state')
    return first, dict(retained_configs=len(configs), expiry_seconds=90,
                       states_s={str(k): v for k, v in frames.items()}, polling=False)
