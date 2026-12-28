"""Experimental single-controller HMA-1 adaptive import policy."""
from struct import pack

from core.bundles import digest
from .balance import _call
from .profile.targets import BASIC, LOCAL, TARGETS
from .reclaim import layout

BASE = layout(LOCAL).base + 0x430
SITE = 0xBD9A
KEYS = {'grid_import_w', 'grid_deadband_w', 'grid_ramp_w'}
# Reassemble native/regulation.s using GNU as for arm-none-eabi.
TEMPLATE = bytes.fromhex("""
 c1 7b 01 29 1e d1 01 7b 04 29 1b d8 90 f8 6c 10
 c1 b9 90 f8 6d 10 01 29 14 d8 b6 f5 00 5f 11 dc
 16 f5 00 5f 0e db 09 a1 0a 88 a6 eb 02 06 00 2e
 08 dd 4a 88 96 42 98 bf 00 26 8a 88 12 b1 96 42
 88 bf 16 46 90 f8 6c 00 70 47 00 bf 00 00 00 00
 00 00 00 bf
""")


# --defsym COMPACT=1. The V230.7 selector joins in r1 with config in r4.
COMPACT_TEMPLATE = bytes.fromhex('''
e57b012d1ed1257b042d1bd894f86c50c5b994f86d50012d14d8b1f5005f11dc
11f5005f0edb09a52a88a1eb0201002908dd6a88914298bf0021aa8812b19142
88bf114694f86c40704700bf00000000000000bf
''')


# Same assembly with --defsym LIVE=1, calling the shared session reader.
LIVE_TEMPLATE = bytes.fromhex('''
c17b012924d1017b042921d890f86c10f1b990f86d1001291ad8b6f5005f17dc
16f5005f14db01b50b49884782b2010cbde80140a6eb0206002e09dd0a4607a1
964298bf00268a8812b1964288bf164690f86c00704700004d45010800000000
000000bf
''')


def parameters(options):
    values = []
    for key, limit in [('grid_import_w', 100), ('grid_deadband_w', 15), ('grid_ramp_w', 800)]:
        value = options.get(key, 0)
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError(f'{key} must be an integer in 0..{limit}')
        if key == 'grid_ramp_w' and 0 < value < 50:
            raise ValueError('grid_ramp_w requires 0 or 50..800 W')
        values.append(value)
    return tuple(values)


def payload(options, target=LOCAL):
    settings = parameters(options)
    live = options.get('live_grid')
    if target is BASIC:
        if live:
            raise ValueError('live settings require V232.2')
        code = COMPACT_TEMPLATE
    elif target is LOCAL:
        code = LIVE_TEMPLATE if live else TEMPLATE
    else:
        raise ValueError('no reviewed grid selector')
    return code[:-8] + pack('<HHH', *settings) + code[-2:] if live or any(settings) else b''


def hook(target):
    """The selected phase and aggregate paths join at this split-mode load."""
    if target is BASIC:
        return 0x2A598, bytes.fromhex('94 f8 6c 40'), _call(0x2A598, layout(target).base + 0x430)
    if target is LOCAL:
        return SITE, bytes.fromhex('90 f8 6c 00'), _call(SITE, BASE)
    raise ValueError('no reviewed grid selector')


def edits(image, options):
    target = TARGETS.get(digest(image))
    if payload(options, target):
        yield hook(target)
