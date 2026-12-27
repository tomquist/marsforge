"""Fixed-length patches guarded by expected original bytes."""


def apply_edits(image, changes, start=0):
    if not 0 <= start <= len(image):
        raise ValueError('invalid application start')
    output = bytearray(image)
    end = start
    for pos, old, new in sorted(changes):
        if pos < end or not old or len(old) != len(new) or image[pos:pos+len(old)] != old:
            raise ValueError(f'overlap, invalid size or unexpected data at {pos:#x}')
        output[pos:pos+len(old)] = new
        end = pos + len(old)
    return bytes(output)
