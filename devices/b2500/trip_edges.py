"""Resolve charge current at protection transitions in a firmware-free Marsemu plant."""
from collections import deque
import json

from .differential import revision
from .faultfarm import bench


def transitions(key, value, duration, trips):
    # This bench uses the default SH367309 EEPROM, hence a *different*
    # voltage and duration from the firmware trial. Leave all FET logic intact.
    plant = bench(pv=[180, 0])
    plant._schedule = lambda: None
    plant._layout_pending = False
    plant.tim8.regs.update({0x3C: int(4374 - 62 * plant.arrays[0].vmp), 0x40: 0})
    plant.gpiob.regs[0x0C] = 1 << 6
    step = plant.dt
    start = round(3 / step)
    stop = start + round(duration / step)
    history = deque(maxlen=3)
    edges = []
    violations = []
    for tick in range(stop + round(5 / step)):
        if tick == start:
            plant.override(key, value)
        if tick == stop:
            plant.override(key)
        before = plant.afe.fets()
        plant._tick()
        after = plant.afe.fets()
        amps = plant.pack.current_a
        if amps > 0 and not before & 2 or amps < 0 and not before & 1:
            violations.append(tick)
        reading = dict(t=round((tick + 1) * step, 6), before=before, after=after,
                       amps=round(amps, 5), trips=sorted(plant.afe.trips))
        if before != after:
            edges.append(dict(surrounding=[*history, reading]))
        elif edges and len(edges[-1]['surrounding']) < 7:
            edges[-1]['surrounding'].append(reading)
        history.append(reading)
    errors = []
    if violations:
        errors.append('current flowed against the FET state at the start of the tick')
    if len(edges) != 2 or any(len(entry['surrounding']) != 7 for entry in edges):
        errors.append('expected both trip and recovery')
    else:
        onset, release = [event['surrounding'] for event in edges]
        if (set(onset[3]['trips']) != trips or onset[3]['after'] & 2 or
                onset[3]['amps'] <= 0 or any(r['amps'] > 0 for r in onset[4:])):
            errors.append('unexpected current or trip at or after onset')
        if release[3]['trips'] or release[3]['after'] != 3 or release[4]['amps'] <= 0:
            errors.append('missing recovery')
    return dict(signal=key, value=value, seconds=duration, tick_s=step, events=edges,
                violations=len(violations), errors=errors)


def run():
    cases = [transitions('ntc1', 'open', 3, {'UTC', 'UTD'}),
             transitions('cell4', 4200, 41, {'OV'})]
    return dict(marsemu=revision(), scope='Marsemu plant only, default AFE EEPROM, 180 W PV, no MCU',
                cases=len(cases), results=cases, status='review' if any(r['errors'] for r in cases) else 'pass')


if __name__ == '__main__':
    report = run()
    print(json.dumps(report, indent=2))
    raise SystemExit(report['status'] != 'pass')
