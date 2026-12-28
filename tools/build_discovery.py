"""Reproduce the stock-independent Thumb code for V232 MQTT discovery."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from devices.b2500.profile.targets import LOCAL

ROOT = Path(__file__).resolve().parents[1] / 'devices/b2500/native'
OUTPUT = ROOT / 'objects' / LOCAL.binding.name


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


def generate(controls=False, extended=False, detail=False, live=False, *, target=LOCAL):
    if not target.native_mqtt:
        raise ValueError('no reviewed native MQTT binding')
    with tempfile.TemporaryDirectory() as work:
        elf = Path(work) / 'discovery.elf'
        header = f'bindings/{target.binding.name}.h'
        script = f'bindings/{target.binding.name}.ld.S'
        sources = ['discovery.c', header, script]
        linker = Path(work)/'firmware.ld'
        defines = []
        extra = ['-include', header]
        names = ['config', 'commands', 'table', 'task']
        if live:
            detail = True
            sources.append('policy.c')
            extra.append('policy.c')
            defines.append('-DLIVE')
            names.extend(['policy', 'policy_ui'])
        if detail:
            extended = True
            defines.append('-DDETAIL')
        if extended:
            controls = True
            sources.append('balance_forecast.c')
            extra.append('balance_forecast.c')
            defines.append('-DEXTENDED')
            names.extend(['balance_forecast', 'extension', 'telemetry'])
        if controls:
            names.extend(['settings', 'render'])
            defines.append('-DCONTROLS')
            extra.append('-Wl,--defsym,controls_build=1')
        subprocess.run(['arm-none-eabi-gcc', '-E', '-P', '-x', 'c', *defines,
                        script, '-o', linker], cwd=ROOT, check=True)
        subprocess.run(['arm-none-eabi-gcc', '-mcpu=cortex-m4', '-mthumb', '-Os',
                        '-ffreestanding', '-fno-builtin', '-nostdlib', '-T', linker,
                        *defines, *extra, 'discovery.c', '-o', elf], cwd=ROOT, check=True)
        sections = {}
        for name in names:
            path = elf.with_suffix('.' + name)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + name,
                            elf, path], check=True)
            data = path.read_bytes()
            if not data:
                raise ValueError(f'empty section {name}')
            sections[name] = data.hex()
        return dict(target=target.sha256,
                    sources={name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                             for name in sources}, sections=sections)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='update the bundled sections for review')
    args = parser.parse_args()
    check_clock()
    for name in LOCAL.binding.hashes:
        output = OUTPUT / (name + '.json')
        generated = generate(name != 'discovery', name == 'adaptive', name == 'cell_diagnostics', name == 'live_control')
        if args.write:
            output.write_text(json.dumps(generated, indent=2) + '\n')
        elif json.loads(output.read_text()) != generated:
            parser.error('generated discovery differs from bundled code')
