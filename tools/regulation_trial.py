"""Test the isolated or full HMA-1 adaptive policy on an offline Marsemu strict plant."""
import argparse
import json
from pathlib import Path

from devices.b2500 import build, differential, regulation
from devices.b2500.profile.targets import TARGETS
from devices.b2500.balance import _call

UID = 'f8621cea4503c5895d14a866'
STEPS = [(0, 200), (65, 450), (78, 250)]


def isolated(image, options):
    """Place only the position-independent helper in free stock padding in memory."""
    target = TARGETS.get(build.digest(image))
    if target is None:
        raise ValueError('requires the V230.7 or V232.2 stock image')
    code = regulation.payload(options, target)
    if not code:
        raise ValueError('choose at least one nonzero regulation parameter')
    base = 0x2FE30
    (site, old, _), = regulation.edits(image, options)
    return build.apply(image, [(site, old, _call(site, base)), (base, b'\xff' * len(code), code)])


def setup_meter(device):
    """Feed numeric status reports to the stock Marsemu setup client.

    Only adapt the setup client's MQTT listener. The broker and MCU still
    exchange the original bytes with unchanged timing.
    """
    from marsemu import configure_self_consumption
    from devices.b2500.local_json import as_pairs

    register = device.control.on
    readback = []

    def subscribe(event, callback):
        if event != 'mqtt_publish':
            return register(event, callback)

        def status(topic, payload):
            if bytes(payload).startswith(b'[1,'):
                payload = as_pairs(bytes(payload).decode()).encode()
                fields = dict(p.split('=', 1) for p in payload.decode().split(','))
                readback.append([round(device.time, 3), int(fields['md']), int(fields['ct_t'])])
            callback(topic, payload)

        # Marsemu creates the setup listener asynchronously on subscription.
        # Restore normal event registration as soon as it has been added.
        device.control.on = register
        register(event, status)

    device.control.on = subscribe
    configure_self_consumption(device)
    return readback


def run(image, local=False, numeric=False):
    from marsemu import B2500, House, configure_self_consumption, connect_house

    setup = dict(uid=bytes.fromhex(UID), strict=True, strict_seed=0)
    if local:
        from datetime import datetime
        from marsemu.fc41d.net import Network
        from devices.b2500.clock import body
        net = Network(mqtt='offline', http='offline', sockets='offline')
        net.fake_cloud = False
        net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$', 200,
                          body(datetime(2026, 1, 1)))
        setup['network'] = net
    device = B2500(image, pv=[300, 300], control_kwargs=setup)
    try:
        cpu = device.control.machine
        house = House({'A': STEPS[0][1]})
        meter = connect_house(device, house)
        extra = {}
        if numeric:
            extra['readback'] = setup_meter(device)
        else:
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
                    grid_w=grid_w, polls=polls, violations=cpu.violations(), **extra)
    finally:
        device.close()


def validate(report):
    """Require both plateaus to settle within the configured control tolerance."""
    if report['strict'] is not True:
        raise ValueError('missing strict mode')
    if report.get('numeric_setup') and not report['candidate'].get('readback'):
        raise ValueError('missing numeric meter readback')
    settings = report['settings']
    for label in ('stock', 'candidate'):
        run = report[label]
        target = settings['grid_import_w'] if label == 'candidate' else 0
        margin = 15 + (settings['grid_deadband_w'] if label == 'candidate' else 0)
        if run['resets'] or run['fault']:
            raise ValueError(f'{label} reset or fault')
        if any(not v['note'] for v in run['violations']):
            raise ValueError(f'{label} strict violation')
        if 'readback' in run and not any(row[1:] == [1, 3] for row in run['readback']):
            raise ValueError(f'{label} did not confirm adaptive mode and CT002')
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
    parser.add_argument('--bundle', type=Path, help='test a complete adaptive bundle with a LAN clock')
    parser.add_argument('--legacy-setup', action='store_true',
                        help='reproduce setup retries with a key-value-only meter client')
    parser.add_argument('--target', type=int)
    parser.add_argument('--deadband', type=int)
    parser.add_argument('--ramp', type=int)
    args = parser.parse_args()
    stock = args.stock.read_bytes()
    if args.bundle:
        if any(v is not None for v in (args.target, args.deadband, args.ramp)):
            parser.error('bundle supplies its own settings')
        original, candidate = build.check(args.bundle)
        options = build.read_json(args.bundle / 'manifest.json')['options']
        if original != stock or 'balance_alert_mv' not in options:
            parser.error('expected an adaptive bundle built from the same stock')
        settings = {key: options.get(key, 0) for key in sorted(regulation.KEYS)}
    else:
        if args.legacy_setup:
            parser.error('--legacy-setup requires a complete bundle')
        settings = dict(grid_import_w=30 if args.target is None else args.target,
                        grid_deadband_w=args.deadband or 0, grid_ramp_w=args.ramp or 0)
        candidate = isolated(stock, settings)
    numeric = bool(args.bundle) and not args.legacy_setup
    runs = [run(stock), run(candidate, local=bool(args.bundle), numeric=numeric)]
    report = dict(revision=differential.revision(), strict=True, seed=0, uid=UID, steps=STEPS,
                  settings=settings, stock=runs[0], candidate=runs[1])
    if numeric:
        report['numeric_setup'] = True
    print(json.dumps(report, indent=2))
    validate(report)
