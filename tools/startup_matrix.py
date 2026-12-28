"""Strict, short paired boot checks. These stop well before MQTT startup."""
import argparse
import gc
import json
from pathlib import Path
import random

from devices.b2500 import build, differential, profile
from tools.paired import hardware


def run(image, spec, seed, pv, load):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.module import Fc41dConfig
    from marsemu.fc41d.net import Network
    device = B2500(image, pv=pv, control_kwargs=dict(
        uid=bytes.fromhex(spec['uid']), strict=True, strict_seed=seed,
        network=Network(mqtt='offline', http='offline', sockets='offline'),
        fc41d=Fc41dConfig(**spec['radio'])))
    cpu = device.control.machine
    entered = []
    try:
        connect_house(device, House({'A': load}))
        entry = int.from_bytes(image[profile.APP+4:profile.APP+8], 'little') & ~1
        cpu.add_code_hook(entry, lambda m: entered.append(m.reset_count))
        device.run(.30)
        notes = cpu.violations()
        if (not cpu.strict or not cpu.guard or cpu.reset_count != 1 or entered != [1] or cpu.fault
                or any(not v['note'] for v in notes) or device.plant.afe.trips):
            raise ValueError(f'early boot failed at seed {seed}: {entered}, {cpu.fault}, {notes}')
        return dict(entry=entered, notes=[{k: v for k, v in n.items() if k != 't'} for n in notes],
                    fets=device.plant.afe.fets(), mask=device.plant.afe.balancing())
    finally:
        device.close()


def campaign(bundle, count):
    if not 1 <= count <= 10000:
        raise ValueError('invalid trial count')
    stock, patched = build.check(bundle)
    if build.digest(stock) != profile.STOCK:
        raise ValueError('requires V232.2')
    rows, outcomes = [], []
    for index in range(count):
        seed = 4200 + index
        rng = random.Random(seed)
        spec = hardware(index+6)
        pv, load = [rng.randrange(401) for _ in range(2)], rng.randrange(1001)
        a, b = [run(image, spec, seed, pv, load) for image in (stock, patched)]
        if a != b:
            raise ValueError(f'boot difference at seed {seed}: {a}, {b}')
        if a not in outcomes:
            outcomes.append(a)
        rows.append(dict(**spec, pv=pv, load=load, seed=seed, outcome=outcomes.index(a)))
        gc.collect()
    return dict(revision=differential.revision(), stock=build.digest(stock), candidate=build.digest(patched),
                strict=True, guard=True, seconds=.30, outcomes=outcomes, runs=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--count', type=int, default=100)
    args = parser.parse_args()
    print(json.dumps(campaign(args.bundle, args.count), indent=2))
