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


def generate(controls=False, extended=False, detail=False, live=False):
    with tempfile.TemporaryDirectory() as work:
        elf = Path(work) / 'discovery.elf'
        sources = ['discovery.c', 'discovery.ld']
        linker = 'discovery.ld'
        extra = []
        if live:
            detail = True
        if detail:
            extended = True
        if extended:
            controls = True
            sources.extend(['balance_forecast.c', 'balance_forecast.ld'])
            extra = ['-DEXTENDED', 'balance_forecast.c']
            if detail:
                extra.append('-DDETAIL')
            linker = Path(work)/'extended.ld'
            linker.write_text((ROOT/'discovery.ld').read_text().replace(' .task 0x', '''
 INCLUDE balance_forecast.ld
 .telemetry 0x080146bc : { *(.telemetry) }
 .extension 0x0802ee00 : { *(.extension) *(.extra) }
 .task 0x'''))
        if live:
            sources.append('policy.c')
            extra.extend(['-DLIVE','policy.c'])
            linker.write_text(linker.read_text().replace(' .task 0x', '''
 stock_number = 0x08007b8f;
 .policy 0x0801454c : { *(.policy_read) . = 68; *(.policy_code) }
 .policy_ui 0x08014c48 : { *(.policy_ui) *(.policy_data) }
 .task 0x'''))
        names = ['config', 'commands', 'table', 'task']
        if live:
            names.extend(['policy', 'policy_ui'])
        if controls:
            names.extend(['settings', 'render'])
            extra.extend(['-DCONTROLS', '-Wl,--defsym,controls_build=1'])
        if extended:
            names.extend(['balance_forecast', 'extension', 'telemetry'])
        subprocess.run(['arm-none-eabi-gcc', '-mcpu=cortex-m4', '-mthumb', '-Os',
                        '-ffreestanding', '-fno-builtin', '-nostdlib', '-T', linker,
                        *extra, 'discovery.c', '-o', elf], cwd=ROOT, check=True)
        sections = {}
        for name in names:
            path = elf.with_suffix('.' + name)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + name,
                            elf, path], check=True)
            data = path.read_bytes()
            if not data:
                raise ValueError(f'empty section {name}')
            sections[name] = data.hex()
        return dict(sources={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (ROOT / name for name in sources)}, sections=sections)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--write', action='store_true', help='update the bundled sections for review')
    args = parser.parse_args()
    check_clock()
    for name in ('discovery', 'controls', 'adaptive', 'cell_diagnostics', 'live_control'):
        output = OUTPUT.with_name(name + '.json')
        generated = generate(name != 'discovery', name == 'adaptive', name == 'cell_diagnostics', name == 'live_control')
        if args.write:
            output.write_text(json.dumps(generated, indent=2) + '\n')
        elif json.loads(output.read_text()) != generated:
            parser.error('generated discovery differs from bundled code')
