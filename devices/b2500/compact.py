"""Fit the HMA-1 services entirely in the application OTA region."""
from struct import pack

from . import post_space
from .profile.targets import BASIC, LOCAL
from .relay import FLASH


def layout(image, target):
    """Keep the original application routines and one complete model table."""
    if (target is not BASIC and target is not LOCAL) or len(image) != 0x30000:
        raise ValueError('unsupported compact layout')
    early = target is BASIC
    slots, changes = post_space.layout(image, target)

    def reserve(start, end):
        start = (start+3) & ~3
        slots.append((start, end-start))

    # Six identical tables contain the model names and region suffixes.
    # Preserve the first copy in the application, including unused rows.
    shift = 0x2ac if early else 0
    tables = [x-shift for x in (0x2b690, 0x2c07a, 0x2c70e, 0x2cb3e, 0x2cf6e, 0x2d39e)]
    model = image[tables[0]:tables[0]+1072]
    if any(image[a:a+1072] != model for a in tables[1:]):
        raise ValueError('model table mismatch')
    names = tables[0]+136
    region = tables[0]+1048
    reserve(tables[1], tables[1]+1072)
    reserve(tables[2], tables[-1]+1072)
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
