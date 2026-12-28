"""Reviewed application slots for the two exact HMA-1 loader/application pairs."""
from collections import Counter
from struct import pack, unpack_from

from .balance import _call
from .profile.targets import BASIC, LOCAL
from .relay import FLASH

# Offsets in the original loader of GPIO, configuration, clock, formatter
# and model names respectively. Never edit these bytes. A different loader
# on the device is incompatible even if the application has the right size.
LIBRARY = {
    BASIC.sha256: (0x1640, 0x179e, 0x2010, 0x2948, 0x3410),
    LOCAL.sha256: (0x1698, 0x17f6, 0x2200, 0x2c0c, 0x3704),
}


def _division(image):
    """The integer formatter calls the same long division and shift helpers."""
    expected = bytearray(image[0x27c:0x2de])
    for offset, helper in [(30, 0x322), (50, 0x304), (68, 0x304)]:
        if expected[offset:offset+4] != _call(0x27c+offset, helper):
            raise ValueError('unexpected shift helper')
        expected[offset:offset+4] = _call(0x7ba8+offset, helper+0x7a34)
    if image[0x7ba8:0x7c0a] != expected or image[0x304:0x342] != image[0x7d38:0x7d76]:
        raise ValueError('division routines differ')


def _calls(image):
    # All local Thumb BLs fit the short displacement used by balance._call.
    for site in range(0x7800, len(image)-3, 2):
        hi, lo = unpack_from('<HH', image, site)
        if hi & 0xf800 == 0xf000 and lo & 0xf800 == 0xf800:
            delta = ((hi & 0x7ff) << 12) | ((lo & 0x7ff) << 1)
            if delta & 0x400000:
                delta -= 0x800000
            yield site, site + 4 + delta


def layout(image, target):
    """Check equivalence before lending any application bytes to the linker."""
    if target not in (BASIC, LOCAL) or len(image) != 0x30000:
        raise ValueError('unsupported compact layout')
    _division(image)
    early = target is BASIC
    gpio, config, clock, formatter, names = LIBRARY[target.sha256]
    slots, changes = [], []

    def reserve(start, end):
        start = (start+3) & ~3
        slots.append((start, end-start))

    # Each stock program contains six copies of the same model and region
    # tables. The HMA lookup indexes the 38 x 24 byte names, also present
    # in the loader. Retain the separate 24-byte region table in the app.
    shift = 0x2ac if early else 0
    tables = [x-shift for x in (0x2b690, 0x2c07a, 0x2c70e, 0x2cb3e, 0x2cf6e, 0x2d39e)]
    model = image[tables[0]:tables[0]+1072]
    if (any(image[a:a+1072] != model for a in tables)
            or image[names:names+912] != model[136:-24]):
        raise ValueError('model table mismatch')
    # Preserve the region suffix at the edge that leaves enough contiguous
    # room for each version's largest section.
    region = (tables[-1] if early else tables[0])+1048
    reserve(tables[0], tables[0]+(1072 if early else 1048))
    reserve(tables[1], tables[1]+1072)
    reserve(tables[2], tables[-1]+(1048 if early else 1072))
    post = 0x14300 if early else 0x1454c
    count = 0
    for site in range(0x7800, len(image), 4):
        ptr = int.from_bytes(image[site:site+4], 'little')-FLASH
        if not tables[0] <= ptr < tables[-1]+1072 or post <= site < post+2404:
            continue
        if ptr in [a+136 for a in tables]:
            dest = names
        elif ptr == tables[4]+1048:
            dest = region
        elif any(a <= ptr < a+1072 for a in tables):
            raise ValueError('unknown model reference')
        else:
            continue
        changes.append((site, pack('<I', FLASH+ptr), pack('<I', FLASH+dest)))
        count += 1
    if count != 11:
        raise ValueError('missing model references')

    # Application offset, loader offset, extent and observed external callers
    # per entry point. Local calls within a shared routine move with it.
    branches = list(_calls(image))
    functions = [
        (0x1222c if early else 0x1243c, gpio, 350, {16:11, 180:6, 200:8, 288:6}),
        (0x12730 if early else 0x12940, config, 294, {0:12, 278:2}),
        (0x1f33c if early else 0x1f6a4, clock, 396, {0:5,32:12,64:24,96:10,128:2}),
        (0x26870 if early else 0x26c64, formatter, 1122, {0:1}),
    ]
    for app, loader, size, calls in functions:
        expected = bytearray(image[loader:loader+size])
        if loader == formatter:
            if expected[792:796] != _call(loader+792, 0x27c):
                raise ValueError('unexpected division helper')
            expected[792:796] = _call(app+792, 0x7ba8)
        if loader == clock:
            # Three PC-relative table pointers have different absolute bases.
            for j in (384,388,392):
                a = int.from_bytes(expected[j:j+4],'little')-FLASH
                b = int.from_bytes(image[app+j:app+j+4],'little')-FLASH
                n = 32 if j==392 else 16
                if image[a:a+n] != image[b:b+n]:
                    raise ValueError('clock lookup mismatch')
                expected[j:j+4] = image[app+j:app+j+4]
        if image[app:app+size] != expected:
            raise ValueError('loader routine mismatch')
        found = Counter()
        for site, dest in branches:
            if app <= dest < app+size and not app <= site < app+size:
                offset = dest-app
                changes.append((site, _call(site, dest), _call(site, loader+offset)))
                found[offset] += 1
        if found != calls:
            raise ValueError('unexpected loader call sites')
        reserve(app, app+size)

    # Keep the linked discovery telemetry, renderer and controls in POST.
    for left,right in [(0,368),(706,804),(1029,1168),(1772,2404)]:
        reserve(post+left,post+right)
    reserve(0x2f7f8-shift,0x2f940-shift)
    # Only use known holes left by the adaptive objects and broker string.
    holes = [(0x2ef54-shift, 0x2f020-shift), (0x2f084-shift, 0x2f0bc-shift)]
    if early:
        holes.append((0x2fe28, 0x30000))
    for start, end in holes:
        if image[start:end] != b'\xff' * (end-start):
            raise ValueError('occupied adaptive slot')
        reserve(start, end)
    return slots, changes
