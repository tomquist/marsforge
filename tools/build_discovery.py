"""Reproduce the stock-independent Thumb code for B2500 MQTT discovery."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

from devices.b2500 import reclaim
from devices.b2500.discovery import POST_ARGUMENTS, table_slot, variant
from devices.b2500.profile.targets import LOCAL, TARGETS

ROOT = Path(__file__).resolve().parents[1] / 'devices/b2500/native'
OUTPUT = ROOT / 'objects'


def check_clock(layout):
    from devices.b2500.local_json import clock_gate, clock_start
    with tempfile.TemporaryDirectory() as work:
        obj = Path(work)/'clock.o'
        elf = Path(work)/'clock.elf'
        subprocess.run(['arm-none-eabi-as', 'clock.s', '-o', obj], cwd=ROOT, check=True)
        symbols = dict(at_timer=layout.at_timer, timer=0x08000001 + layout.timer,
                       clock_call=0x08000000 + layout.clock_call, clock_gate=0x08000000 + layout.gate)
        subprocess.run(['arm-none-eabi-ld', *(f'--defsym={k}={v}' for k, v in symbols.items()),
                        '-T', 'clock.ld', obj, '-o', elf], cwd=ROOT, check=True)
        for section, expected in [('gate', clock_gate(layout)), ('call', list(clock_start(layout))[-1][2])]:
            path = elf.with_suffix('.' + section)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.' + section,
                            elf, path], check=True)
            if path.read_bytes() != expected:
                raise ValueError(f'embedded clock {section} differs from assembly')


def check_placement(elf, target, controls, extended):
    """Compare the ELF addresses with the slots used by the patch builder."""
    listing = subprocess.check_output(['arm-none-eabi-objdump', '-h', elf], text=True)
    sections = {}
    for line in listing.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0].isdigit():
            sections[fields[1]] = int(fields[3], 16)
    layout = target.binding.telemetry
    expected = {'.config': layout.runtime_format + 0x104, '.commands': layout.cells_format + 0x98,
                '.task': layout.upload_format + 8, '.table': table_slot(target, controls)[0]}
    if controls:
        start, _ = POST_ARGUMENTS[target.sha256]
        expected.update({'.render': start + 4, '.settings': start + 0x170})
    if extended:
        slots = reclaim.layout(target)
        expected.update({'.balance_forecast': slots.base, '.extension': slots.base + 0x200,
                         '.telemetry': slots.cloud_base})
    for section, offset in expected.items():
        if sections.get(section) != 0x08000000 + offset:
            raise ValueError(f'{layout.firmware} {section} linked outside mapped slot')


def generate(controls=False, extended=False, detail=False, live=False, *, target=LOCAL):
    if not target.native_mqtt:
        raise ValueError('no reviewed native MQTT binding')
    if variant(controls, extended, detail, live) not in target.binding.hashes:
        raise ValueError('unsupported discovery variant')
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
        check_placement(elf, target, controls, extended)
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
    for target in TARGETS.values():
        if not target.native_mqtt:
            continue
        check_clock(target.binding.telemetry)
        for name in target.binding.hashes:
            output = OUTPUT / target.binding.name / (name + '.json')
            generated = generate(name != 'discovery', name == 'adaptive', name == 'cell_diagnostics',
                                 name == 'live_control', target=target)
            if args.write:
                output.parent.mkdir(exist_ok=True)
                output.write_text(json.dumps(generated, indent=2) + '\n')
            elif json.loads(output.read_text()) != generated:
                parser.error(f'generated discovery differs from {output}')
