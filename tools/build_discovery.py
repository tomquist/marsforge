"""Reproduce the stock-independent Thumb code for V232 MQTT discovery."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1] / 'devices/b2500/native'
OUTPUT = ROOT / 'discovery.json'


def check_clock():
    from devices.b2500.local_json import CLOCK_GATE, clock_start
    with tempfile.TemporaryDirectory() as work:
        obj = Path(work)/'clock.o'
        elf = Path(work)/'clock.elf'
        subprocess.run(['arm-none-eabi-as', 'clock.s', '-o', obj], cwd=ROOT, check=True)
        subprocess.run(['arm-none-eabi-ld', '-T', 'clock.ld', obj, '-o', elf], cwd=ROOT, check=True)
        for section, expected in [('gate', CLOCK_GATE), ('call', list(clock_start())[-1][2])]:
            path = elf.with_suffix('.' + section)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + section,
                            elf, path], check=True)
            if path.read_bytes() != expected:
                raise ValueError(f'embedded clock {section} differs from assembly')


def generate(controls=False):
    with tempfile.TemporaryDirectory() as work:
        elf = Path(work) / 'discovery.elf'
        subprocess.run(['arm-none-eabi-gcc', '-mcpu=cortex-m4', '-mthumb', '-Os',
                        '-ffreestanding', '-fno-builtin', '-nostdlib', '-T', 'discovery.ld',
                        *(['-DCONTROLS', '-Wl,--defsym,controls_build=1'] if controls else []), 'discovery.c', '-o', elf], cwd=ROOT, check=True)
        sections = {}
        for name in ('config', 'commands', 'table', 'task') + (('settings','render') if controls else ()):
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
    check_clock()
    for enabled in (False, True):
        output = OUTPUT.with_name('controls.json') if enabled else OUTPUT
        generated = generate(enabled)
        if args.write:
            output.write_text(json.dumps(generated, indent=2) + '\n')
        elif json.loads(output.read_text()) != generated:
            parser.error('generated discovery differs from bundled code')
