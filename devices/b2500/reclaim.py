"""Losslessly pack fixed-width stock text tables in HMA-1 local MCU builds."""
from dataclasses import dataclass

from core.bundles import digest
from .profile.targets import BASIC, LOCAL, TARGETS
from .balance import _call

KEYS = {'reclaim_flash'}
START = 0x2DAF0
RESTORE = 0x2EB44
BASE = 0x2EC00
END = 0x2F0BC
CAPACITY = END - BASE
CLOUD_BASE = 0x146BC
CLOUD_END = 0x14852
CLOUD_CAPACITY = CLOUD_END - CLOUD_BASE
# Flash position, characters, trailing equals signs, in RAM destination order.
TABLES = ((START, 1624, 2), (0x2EA3C, 1664, 0), (0x2E14C, 2284, 1))
ALPHABET = b'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'
# Assembled from native/reclaim.s. Last 64 bytes are the lookup table.
CODE = bytes.fromhex(
    '70b5194919a2a0f5805040f2961300f015f83d2400f8014c00f8024cd430d43040f2a013'
    '00f00af800f5c07040f23b2300f004f83d2400f8014c70bd0c784d788e7844ea052444ea'
    '06440331042604f03f05555d00f8015ba409013ef7d1013becd1037070470000f0da0208'
) + ALPHABET


@dataclass(frozen=True)
class Layout:
    start: int
    restore: int
    base: int
    cloud_base: int
    hook: int
    copies: bytes

    @property
    def end(self):
        return self.base + CAPACITY

    @property
    def cloud_end(self):
        return self.cloud_base + CLOUD_CAPACITY

    @property
    def code(self):
        # Position-independent apart from the source address before the alphabet.
        return CODE[:-68] + (0x08000000 + self.start).to_bytes(4, 'little') + ALPHABET


def layout(target):
    if target is LOCAL:
        return Layout(START, RESTORE, BASE, CLOUD_BASE, 0x16566,
                      bytes.fromhex('2f49a0f58050f1f7f6fa2d492e48f1f7f2fa2d492948f1f7eefa'))
    if target is BASIC:
        return Layout(0x2D844, 0x2E898, 0x2E954, 0x14470, 0x1631A,
                      bytes.fromhex('2f49a0f58050f1f71cfc2d492e48f1f718fc2d492948f1f714fc'))
    raise ValueError('no reviewed stock text layout')


# Two non-overlapping sections of the dedicated HTTP upload routine.
# Leave literal pools, the LAN clock, TLS initialization and other users alone.
POST = {'policy': (0x1454C, 0x146B4), 'policy_ui': (0x14C48, 0x14EB0)}


def retire_post(image, code, *, chain=False):
    # Leave the clock state at 2 when connected. State 1 would restart time sync.
    # Retain the disconnected branch and timer clear at 13df8.
    yield 0x13DEA, bytes.fromhex('10b100f0aefb'), bytes.fromhex('10b100bf00bf')
    for name, (start, end) in POST.items():
        if len(code[name]) > end - start:
            raise ValueError('oversized live control section')
        yield start, image[start:end], code[name].ljust(end - start, b'\xff')
    if not chain:
        yield 0x18ECE, _call(0x18ECE, 0x7B8E), _call(0x18ECE, 0x14590)


def pack(image, target=LOCAL):
    """Put four character indices in each little-endian 24-bit word."""
    output = bytearray()
    # The string table has identical internal dimensions on both images.
    offset = layout(target).start - START
    for pos, count, padding in TABLES:
        pos += offset
        if image[pos+count-padding:pos+count+1] != b'=' * padding + b'\0':
            raise ValueError('unexpected stock text layout')
        chars = image[pos:pos+count-padding] + b'A' * padding
        if any(c not in ALPHABET for c in chars):
            raise ValueError('unexpected stock character')
        for i in range(0, count, 4):
            word = sum(ALPHABET.index(chars[i+j]) << (6*j) for j in range(4))
            output.extend(word.to_bytes(3, 'little'))
    return bytes(output)


def edits(image, options, payload=b'', cloud=b''):
    """Payload is linked internally at BASE. Never supplied by a recipe."""
    target = TARGETS.get(digest(image))
    region = layout(target)
    if (options.get('reclaim_flash') is not True
            or options.get('local_json') is not True):
        raise ValueError('reclaim_flash requires the exact HMA-1 local recipe')
    if not isinstance(payload, bytes) or len(payload) > CAPACITY:
        raise ValueError('invalid or oversized reclaimed payload')
    if not isinstance(cloud, bytes) or len(cloud) > CLOUD_CAPACITY:
        raise ValueError('invalid or oversized report payload')
    if cloud and options.get('mqtt_discovery') is not True:
        raise ValueError('reusing POST code requires local discovery')
    packed = pack(image, target)
    if region.start + len(packed) > region.restore or region.restore + len(region.code) > region.base:
        raise ValueError('reclaimed sections overlap')
    # Replace only the three copies, keeping all stock length/config stores.
    yield region.hook, region.copies, _call(region.hook, region.restore) + b'\x00\xbf' * 11
    data = packed.ljust(region.restore - region.start, b'\xff') + region.code
    data = data.ljust(region.base - region.start, b'\xff') + payload
    yield region.start, image[region.start:region.end], data.ljust(region.end - region.start, b'\xff')
    if options.get('mqtt_discovery') is True:
        # Discovery already replaces the POST format with "local=1".
        # This second call site has three embedded jumps inside its
        # argument stores. Retarget the TBB slots and conditional edges
        # to their relocated jumps before releasing the entire interval.
        # Both reviewed POST routines have identical relative branch offsets.
        if target is BASIC and options.get('live_grid'):
            raise ValueError('live settings require V232.2')
        offset = region.cloud_base - CLOUD_BASE
        if not options.get('live_grid'):
            yield 0x14568 + offset, bytes.fromhex('fd6efc'), bytes.fromhex('ab6eaa')
            yield 0x14698 + offset, bytes.fromhex('7ed0'), bytes.fromhex('0dd0')
            yield 0x146A0 + offset, bytes.fromhex('7ad1'), bytes.fromhex('09d1')
            yield 0x146A8 + offset, bytes.fromhex('76da'), bytes.fromhex('05da')
        # B 14852 (format), 1485e (alternate), 14d94 (6), 14d0e (4).
        jumps = bytes.fromhex('cde0 d2e0 6ce3 28e3')
        yield (region.cloud_base - 8, image[region.cloud_base - 8:region.cloud_end],
               jumps + cloud.ljust(CLOUD_CAPACITY, b'\xff'))


def allocate(sections, fixed=None, target=LOCAL):
    """Place internal code at linked offsets and fit relocatable data into gaps.

    Return file offsets by name, plus the two payloads for edits(). Allocate
    fixed sections first and then use deterministic first fit by decreasing
    size. No relocation of linked instructions is attempted.
    """
    if fixed is None:
        fixed = {}
    if (not isinstance(sections, dict) or not isinstance(fixed, dict)
            or not fixed.keys() <= sections.keys()
            or any(not isinstance(k, str) or not k or type(v) is not bytes or not v
                   for k, v in sections.items())
            or any(type(pos) is not int or pos % 4 for pos in fixed.values())):
        raise ValueError('invalid section map or unaligned offset')
    area = layout(target)
    holes = [(area.base, area.end), (area.cloud_base, area.cloud_end)]
    locations = {}
    names = sorted(sections, key=lambda k: (k not in fixed, -len(sections[k]), k))
    for name in names:
        for i, (start, end) in enumerate(holes):
            pos = fixed.get(name, (start + 3) & ~3)
            stop = pos + len(sections[name])
            if start <= pos and stop <= end:
                holes[i:i+1] = [(start, pos), (stop, end)]
                locations[name] = pos
                break
        else:
            raise ValueError(f'no aligned space for {name} or overlapping linked section')

    def region(start, end):
        result = bytearray()
        for name, pos in sorted(locations.items(), key=lambda pair: pair[1]):
            if start <= pos < end:
                result.extend(b'\xff' * (pos - start - len(result)))
                result.extend(sections[name])
        return bytes(result)

    return locations, region(area.base, area.end), region(area.cloud_base, area.cloud_end)
