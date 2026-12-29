"""HMA-1 power limits and optional local runtime control."""
import json
from struct import pack

from core.bundles import digest
from .balance import _call
from .discovery import NATIVE, local_broker
from .profile.targets import BASIC

HASHES = {
    'compact_mqtt': '78f081fac07f4ad5a713c1016ed11faf428f6782a9dbdcc690345ec39f2ce3ea',
    'local_mqtt': 'bd0a3aa58914666d6f9742c377191504271b6231af5a91050e63b4f2d9660fa0',
}
KEYS = {'power_controls', 'inhibit_charge', 'inhibit_discharge', 'passthrough',
        'soc_min', 'soc_max'}


def settings(options):
    for key in ('inhibit_charge', 'inhibit_discharge', 'power_controls'):
        if key in options and options[key] is not True:
            raise ValueError(f'{key} must be true')
    mode = options.get('passthrough', 'auto')
    if mode not in ('auto', 'off', 'direct'):
        raise ValueError('passthrough must be auto, off or direct')
    low, high = options.get('soc_min', 0), options.get('soc_max', 100)
    if type(low) is not int or type(high) is not int or not (0 <= low and low + 2 <= high <= 100):
        raise ValueError('SOC limits must be 0..100 with at least two percentage points between them')
    if options.get('power_controls') and not local_broker(options.get('mqtt_host')):
        raise ValueError('power_controls requires a private MQTT broker')
    inhibit = int('inhibit_charge' in options) + 2 * ('inhibit_discharge' in options)
    return bytes([inhibit, ('auto', 'off', 'direct').index(mode), inhibit, low, 0 if high == 100 else high, 0, 0, 0])


def jump(site, dest):
    code = bytearray(_call(site, dest))
    code[3] ^= 0x40  # B.W rather than BL, preserving the original return address
    return bytes(code)


def dispatch_site(target):
    return 0x1e264 if target is BASIC else 0x1e530


def edits(image, options, target):
    basic = target is BASIC
    data = settings(options)
    path = NATIVE / 'objects' / target.binding.name / 'routing.json'
    raw = path.read_bytes()
    if digest(raw) != HASHES[target.binding.name]:
        raise ValueError('unrecognized routing build')
    obj = json.loads(raw)
    if any(digest((NATIVE/name).read_bytes()) != sha for name,sha in obj['sources'].items()):
        raise ValueError('routing source and bundled code differ')
    code = bytearray.fromhex(obj['code'])
    offsets = obj['offsets']
    table = 0x2d0f2 if basic else 0x2d39e
    first = 0x2b3e4 if basic else 0x2b690
    base = table+2
    if len(code)>1070 or image[table:table+1072] != image[first:first+1072]:
        raise ValueError('routing object requires a duplicate model table')
    # Only the name column of this last copy is referenced.
    for site in ((0x230b0,0x2b278) if basic else (0x234a4,0x2b524)):
        yield site, pack('<I',0x08000088+table), pack('<I',0x08000088+first)
    pos = offsets['defaults']
    code[pos:pos+len(data)] = data
    if options.get('power_controls'):
        site = 0x18c82 if basic else 0x18ece
        if options.get('live_grid'):
            pos = offsets['previous_number']
            code[pos:pos+4] = jump(base+pos,0x14590)
        yield site, _call(site,0x7b8e), _call(site,base+offsets['command'])
    yield base, image[base:base+len(code)], bytes(code)
    for name, site, saved in (
            ('pv', 0x29e24 if basic else 0x2a230, '70b50446'),
            ('direct', 0x29ea4 if basic else 0x2a2b0, '70b50546'),
            ('output', 0x16c9c if basic else 0x16ee8, '70b50546')):
        yield site, bytes.fromhex(saved), jump(site,base+offsets[name])
    init = 0x1df28 if basic else 0x1e1f0
    yield init, _call(init,0x7ace), _call(init,base+offsets['initialize'])
    dispatch = dispatch_site(target)
    yield dispatch, bytes.fromhex('5248007b' if basic else '5148007b'), _call(dispatch,base+offsets['dispatch'])
    for site in ((0x1e2a6,0x1e72e) if basic else (0x1e572,0x1ea04)):
        yield site, _call(site,0x2af60 if basic else 0x2b20c), _call(site,base+offsets['qualify'])
    for site in ((0x1e392,0x1e542) if basic else (0x1e65e,0x1e818)):
        yield site, bytes.fromhex('b0f85300'), _call(site,base+offsets['retain'])


def command(mode='auto', pause_charge=False, pause_discharge=False, reserve=0, ceiling=100):
    options = dict(passthrough=mode, soc_min=reserve, soc_max=ceiling)
    if pause_charge:
        options['inhibit_charge'] = True
    if pause_discharge:
        options['inhibit_discharge'] = True
    _, route, flags, low, high, *_ = settings(options)
    return f'cd=91,p={route}{flags & 1}{flags >> 1}{low:02}{high:02}'
