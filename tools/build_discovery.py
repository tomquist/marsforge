"""Reproduce the stock-independent Thumb code for V232 MQTT discovery."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / 'devices/b2500/native'
OUTPUT = ROOT / 'discovery.json'


def generate():
    with tempfile.TemporaryDirectory() as work:
        elf = Path(work) / 'discovery.elf'
        subprocess.run(['arm-none-eabi-gcc', '-mcpu=cortex-m4', '-mthumb', '-Os',
                        '-ffreestanding', '-fno-builtin', '-nostdlib', '-T', 'discovery.ld',
                        'discovery.c', '-o', elf], cwd=ROOT, check=True)
        sections = {}
        for name in ('config', 'commands', 'table', 'task'):
            path = elf.with_suffix('.' + name)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + name,
                            elf, path], check=True)
            data = path.read_bytes()
            if not data:
                raise ValueError(f'empty section {name}')
            sections[name] = data.hex()
        return dict(sources={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (ROOT / 'discovery.c', ROOT / 'discovery.ld')}, sections=sections)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='update the bundled sections for review')
    args = parser.parse_args()
    generated = generate()
    if args.write:
        OUTPUT.write_text(json.dumps(generated, indent=2) + '\n')
    elif json.loads(OUTPUT.read_text()) != generated:
        parser.error('generated discovery differs from bundled code')
