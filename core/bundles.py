"""Family-independent bundle storage and reproducible file activation."""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f'duplicate option: {key}')
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique)


def save(directory, stock, patched, manifest):
    directory.mkdir(mode=0o700)
    (directory / 'stock.bin').write_bytes(stock)
    (directory / 'patched.bin').write_bytes(patched)
    (directory / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')


def check(directory, build):
    stock = (directory / 'stock.bin').read_bytes()
    manifest = read_json(directory / 'manifest.json')
    if not isinstance(manifest, dict):
        raise ValueError('invalid manifest')
    patched, expected = build(stock, manifest.get('options'))
    if expected != manifest or (directory / 'patched.bin').read_bytes() != patched:
        raise ValueError('bundle differs from reproducible build')
    return stock, patched


def activate(directory, build, rollback=False, expected=None):
    """Atomically switch a Marsemu image, preserving both inputs and external state."""
    stock, patched = check(directory, build)
    if expected is not None and digest(patched) != expected:
        raise ValueError('bundle changed during verification')
    target = directory / 'active.bin'
    if target.is_symlink() or (target.exists() and target.read_bytes() not in (stock, patched)):
        raise ValueError('refusing to replace unrecognized active image')
    data = stock if rollback else patched
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return digest(data)
