"""Append two raw heatsink NTC channels to the V232 electrical report."""
import struct


def edits(image, local=False, base=0x2FE80):
    # The 32 existing integer arguments occupy r2, r3 and 30 stack
    # words. Reserve two additional words and preserve 8-byte alignment.
    yield 0x1B3EA, b'\x9f\xb0', b'\xa1\xb0'
    yield 0x1B540, b'\x1f\xb0', b'\x21\xb0'
    # Replace ldr r1, =format / mov r0, r4 with BL to a small leaf.
    # LR is already saved by the prologue. Original sprintf and strlen
    # remain unchanged. The sensor routine only touches r0 and r1.
    delta = base - (0x1B530 + 4)
    branch = struct.pack('<HH', 0xF000 | (delta >> 12), 0xF800 | ((delta >> 1) & 0x7FF))
    yield 0x1B530, bytes.fromhex('0b49 2046'), branch
    code = bytes.fromhex(
        '0349 '  # ldr r1, [pc, #12]     ADC2 DMA buffer
        'c888 '  # ldrh r0, [r1, #6]    slot 3
        '1e90 '  # str r0, [sp, #120]
        '0889 '  # ldrh r0, [r1, #8]    slot 4
        '1f90 '  # str r0, [sp, #124]
        '02a1 '  # adr r1, new_format
        '2046 '  # mov r0, r4
        '7047 '  # bx lr
        '987e0020'
    )
    fmt = image[0x2F4E8:].split(b'\0', 1)[0]
    if len(fmt) != 193 or fmt.count(b'%d') != 32:
        raise ValueError('unexpected electrical report')
    extra = code + fmt + b',ntc1=%d,ntc2=%d\0'
    if local:
        from .local_json import frame
        extra = code + frame(16, 34) + b'\0'
    yield base, image[base:base+len(extra)] if base == 0x2F4E8 else b'\xff' * len(extra), extra
