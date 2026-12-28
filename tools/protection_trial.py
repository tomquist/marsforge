"""Inject simulated cell and temperature faults under identical varying loads."""
import argparse
import json
from pathlib import Path
import random

from devices.b2500 import build, differential, profile
from tools.paired import hardware

FAULTS = {5: ('cell4', 3950), 9: ('cell4', None), 14: ('cell9', 2050),
          18: ('cell9', None), 23: ('ntc1', 85), 27: ('ntc1', None)}


def run(image, seed, levels):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.module import Fc41dConfig
    from marsemu.fc41d.net import Network
    from marsemu.periph.sh367309 import BALANCEH, BALANCEL
    spec = hardware(25)
    device = B2500(image, pv=[300, 300], control_kwargs=dict(
        uid=bytes.fromhex(spec['uid']), strict=True, strict_seed=seed,
        network=Network(mqtt='offline', http='offline', sockets='offline'),
        fc41d=Fc41dConfig(**spec['radio'])))
    cpu, afe = device.control.machine, device.plant.afe
    writes, changes, errors = [], [], []

    def write(reg, value):
        if reg in (BALANCEH, BALANCEL):
            writes.append([round(device.time, 3), reg, value])

    try:
        house = House({'A': 400})
        connect_house(device, house)
        afe.write_hook = write
        with differential.observe_ticks(device.plant) as ticks:
            for t, (a, b, load) in enumerate(levels):
                if t in FAULTS:
                    device.plant.override(*FAULTS[t])
                device.set_pv([a, b])
                house.loads['A'] = load
                device.run(1)
                if len(ticks) != 100 or any(r["ms"] != 1000*t + 10*(i+1) for i, r in enumerate(ticks)):
                    raise ValueError(f"missing plant ticks at {t}s")
                for tick in ticks:
                    if not changes or changes[-1][1:] != [tick['after'], tick['fets_after']]:
                        changes.append([tick['ms'], tick['after'], tick['fets_after']])
                    issues = list(differential.gate_issues(tick))
                    if issues:
                        errors.append([tick['ms'], issues])
                ticks.clear()
        return dict(image=build.digest(image), strict=cpu.strict, fault=str(cpu.fault) if cpu.fault else None,
                    resets=cpu.reset_count-1, violations=cpu.violations(), transitions=changes,
                    gate_errors=errors, balance_writes=writes)
    finally:
        device.close()


def validate(a, b):
    if a['image'] != profile.STOCK or b['image'] == profile.STOCK:
        raise ValueError('incorrect baseline')
    for row in (a, b):
        if (not row['strict'] or row['fault'] or row['resets'] or row['gate_errors'] or row['balance_writes']
                or any(not v['note'] for v in row['violations'])):
            raise ValueError('unexpected health or gate findings')
        for lo, hi, fault in [(5000,9000,'OV'), (14000,18000,'UV'), (23000,27000,'OTC')]:
            if not any(lo <= t <= hi and fault in trips for t, trips, _ in row['transitions']):
                raise ValueError('missing protection '+fault)
        if row['transitions'][-1][1:] != [[], 3]:
            raise ValueError('protection did not recover')
    if a['transitions'] != b['transitions']:
        raise ValueError('different protection transitions')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    stock, patched = build.check(parser.parse_args().bundle)
    rng = random.Random(4242)
    levels = [[rng.randrange(401), rng.randrange(401), rng.randrange(1001)] for _ in range(32)]
    a, b = [run(image, 4242, levels) for image in (stock, patched)]
    print(json.dumps(dict(stock=a, candidate=b, levels=levels, faults=FAULTS,
                          revision=differential.revision()), indent=2))
    validate(a, b)
