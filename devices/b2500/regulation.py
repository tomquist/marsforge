"""Experimental single-controller V232.2 adaptive import policy."""
from struct import pack

from .balance import _call

BASE = 0x2F030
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


def payload(options):
    settings = parameters(options)
    return TEMPLATE[:-8] + pack('<HHH', *settings) + TEMPLATE[-2:] if any(settings) else b''


def edits(image, options):
    if payload(options):
        yield SITE, bytes.fromhex('90 f8 6c 00'), _call(SITE, BASE)
