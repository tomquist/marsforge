"""Append two raw heatsink NTC channels to the electrical report."""
import struct
from .profile.targets import LOCAL


def edits(image, local=False, base=0x2FE80, *, layout=LOCAL.binding.telemetry):
    entry = layout.electrical_entry
    # The 32 existing integer arguments occupy r2, r3 and 30 stack
    # words. Reserve two additional words and preserve 8-byte alignment.
    yield entry + 2, b'\x9f\xb0', b'\xa1\xb0'
    yield entry + 0x158, b'\x1f\xb0', b'\x21\xb0'
    # Replace ldr r1, =format / mov r0, r4 with BL to a small leaf.
    # LR is already saved by the prologue. Original sprintf and strlen
    # remain unchanged. The sensor routine only touches r0 and r1.
    delta = base - (entry + 0x148 + 4)
    branch = struct.pack('<HH', 0xF000 | (delta >> 12), 0xF800 | ((delta >> 1) & 0x7FF))
    yield entry + 0x148, bytes.fromhex('0b49 2046'), branch
    code = bytes.fromhex(
        '0349 '  # ldr r1, [pc, #12]     ADC2 DMA buffer
        'c888 '  # ldrh r0, [r1, #6]    slot 3
        '1e90 '  # str r0, [sp, #120]
        '0889 '  # ldrh r0, [r1, #8]    slot 4
        '1f90 '  # str r0, [sp, #124]
        '02a1 '  # adr r1, new_format
        '2046 '  # mov r0, r4
        '7047 '  # bx lr
    ) + struct.pack('<I', layout.adc_buffer)
    fmt = image[layout.electrical_format:].split(b'\0', 1)[0]
    if len(fmt) != 193 or fmt.count(b'%d') != 32:
        raise ValueError('unexpected electrical report')
    extra = code + fmt + b',ntc1=%d,ntc2=%d\0'
    if local:
        from .local_json import frame
        extra = code + frame(16, 34) + b'\0'
    yield base, image[base:base+len(extra)] if base == layout.electrical_format else b'\xff' * len(extra), extra
