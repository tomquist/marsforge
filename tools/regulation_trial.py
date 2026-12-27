"""Isolate the V232 adaptive policy on an offline Marsemu strict plant."""
import argparse
import json
from pathlib import Path

from devices.b2500 import build, differential, profile, regulation
from devices.b2500.balance import _call

UID = 'f8621cea4503c5895d14a866'
STEPS = [(0, 200), (65, 450), (78, 250)]


def isolated(image, options):
    """Place only the position-independent helper in free stock padding in memory."""
    if build.digest(image) != profile.STOCK:
        raise ValueError('requires the V232.2 stock image')
    code = regulation.payload(options)
    if not code:
        raise ValueError('choose at least one nonzero regulation parameter')
    base = 0x2FE30
    (site, old, _), = regulation.edits(image, options)
    return build.apply(image, [(site, old, _call(site, base)), (base, b'\xff' * len(code), code)])


def run(image):
    from marsemu import B2500, House, configure_self_consumption, connect_house

    device = B2500(image, pv=[300, 300], control_kwargs=dict(uid=bytes.fromhex(UID), strict=True, strict_seed=0))
    try:
        cpu = device.control.machine
        house = House({'A': STEPS[0][1]})
        meter = connect_house(device, house)
        configure_self_consumption(device)
        grid_w, polls = [], []
        loads = dict(STEPS)
        for t in range(90):
            if t in loads:
                house.loads['A'] = loads[t]
            device.run(1)
            grid_w.append(round(house.grid()['A'], 1))
            polls.append(meter.polls)
        if not cpu.strict or cpu.fault or cpu.reset_count != 1:
            raise RuntimeError('strict mode missing, CPU fault or unexpected reset')
        return dict(image=build.digest(image), resets=cpu.reset_count-1, fault=cpu.fault,
                    grid_w=grid_w, polls=polls, violations=cpu.violations())
    finally:
        device.close()


def validate(report):
    """Require both plateaus to settle within the configured control tolerance."""
    if report['strict'] is not True:
        raise ValueError('missing strict mode')
    settings = report['settings']
    for label in ('stock', 'candidate'):
        run = report[label]
        target = settings['grid_import_w'] if label == 'candidate' else 0
        margin = 15 + (settings['grid_deadband_w'] if label == 'candidate' else 0)
        if run['resets'] or run['fault']:
            raise ValueError(f'{label} reset or fault')
        if any(not v['note'] for v in run['violations']):
            raise ValueError(f'{label} strict violation')
        if len(run['grid_w']) != 90 or len(run['polls']) != 90:
            raise ValueError(f'{label} incomplete run')
        for end in (78, 90):
            if run['polls'][end-1] <= run['polls'][end-4]:
                raise ValueError(f'{label} missing CT polls at {end} s')
            if max(abs(x - target) for x in run['grid_w'][end-3:end]) > margin:
                raise ValueError(f'{label} failed to settle at {end} s')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('--target', type=int, default=30)
    parser.add_argument('--deadband', type=int, default=0)
    parser.add_argument('--ramp', type=int, default=0)
    args = parser.parse_args()
    settings = dict(grid_import_w=args.target, grid_deadband_w=args.deadband, grid_ramp_w=args.ramp)
    stock = args.stock.read_bytes()
    candidate = isolated(stock, settings)
    runs = [run(stock), run(candidate)]
    report = dict(revision=differential.revision(), strict=True, seed=0, uid=UID, steps=STEPS,
                  settings=settings, stock=runs[0], candidate=runs[1])
    print(json.dumps(report, indent=2))
    validate(report)
