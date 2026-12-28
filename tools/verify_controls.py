"""Exercise both directions of native discovery controls in an isolated Marsemu plant."""
import argparse
import json
from pathlib import Path

from devices.b2500.discovery import entity_count, observation_seconds
from devices.b2500.build import check, digest, read_json
from devices.b2500.discovery import CONTROL_FIELDS, GRID_NUMBERS, check_control
from devices.b2500.local_json import unpack


def trial(bundle, trace=False, retry_grid=False, strict=False, retry_unconfirmed=False):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network

    _, image = check(bundle)
    options = read_json(bundle / 'manifest.json')['options']
    if not options.get('mqtt_controls'):
        raise ValueError('requires the controls recipe')
    strict = strict or 'balance_alert_mv' in options
    fields = {k: field for k, (field, _) in CONTROL_FIELDS.items()}
    if options.get('live_grid'):
        fields.update({56: 'grid_import_w', 57: 'grid_deadband_w'})
    net = Network(mqtt='offline', http='offline', sockets='offline')
    device = B2500(image, pv=[300, 300], control_kwargs={'uid': bytes(range(12)), 'network': net, **({'strict': True} if strict else {})})
    configs, subs, reports, rounds = {}, [], [], []
    period = options.get('mqtt_publish_interval_s', 10)

    def publish(topic, payload):
        if topic.startswith('homeassistant/'):
            configs[int(topic.split('/')[3])] = json.loads(payload)
        if topic.startswith('mf/') and topic.endswith('/1'):
            values = unpack(payload.decode() if isinstance(payload, bytes) else payload)
            reports.append((round(device.time, 3), {f: values[f] for f in fields.values()}))

    try:
        connect_house(device, House({'A': 400}))
        device.control.on('mqtt_subscribe', subs.append)
        device.control.on('mqtt_publish', publish)
        dispatch, words = [], []
        machine = device.control.machine
        if trace and options.get('live_grid'):
            machine.add_code_hook(0x08014590, lambda m: dispatch.append(round(device.time, 3)))
        device.run(observation_seconds(options))
        if len(subs) != 1 or len(configs) != entity_count(options) or not reports:
            raise ValueError('incomplete discovery')
        ident = subs[0].split('/')[3]
        initial = reports[-1][1]
        changed = {f: (80 if v != 80 else 90) if f == 'do' else 1-v for f, v in initial.items()}
        if options.get('live_grid'):
            changed.update(grid_import_w=65 if initial['grid_import_w'] != 65 else 30,
                           grid_deadband_w=4 if initial['grid_deadband_w'] != 4 else 0)
        for target in (changed, initial):
            commands = []
            for key, field in fields.items():
                cfg = configs[key]
                check_control(cfg, ident, key)
                value = str(target[field])
                if field == 'do' or key in GRID_NUMBERS:
                    command = cfg['cmd_tpl'].replace('{{value|int}}', value)
                else:
                    command = cfg['pl_on' if value == cfg['stat_on'] else 'pl_off']
                device.control.mqtt_inject(cfg['cmd_t'], command)
                commands.append(command)
                device.run(1)
                if trace and options.get('live_grid'):
                    words.append([round(device.time, 3), command, bytes(machine.read(0x2000e3a8, 4)).hex()])
            count = len(reports)
            device.run(period + 5)
            retries = []
            if ((retry_unconfirmed or (retry_grid and options.get('live_grid')))
                    and len(reports) > count and reports[-1][1] != target):
                # Replay only unconfirmed idempotent setters. Preserve the
                # first mismatch in the evidence and require a new report.
                for key, command in zip(fields, commands):
                    field = fields[key]
                    if (retry_unconfirmed or key in GRID_NUMBERS) and reports[-1][1][field] != target[field]:
                        retries.append(dict(command=command, before=reports[-1]))
                        device.control.mqtt_inject(configs[key]['cmd_t'], command)
                        device.run(1)
                if retries:
                    count = len(reports)
                    device.run(period + 5)
            if len(reports) <= count or reports[-1][1] != target:
                raise ValueError(f'expected {target}, got {reports[-1]} after {commands}')
            rounds.append(dict(commands=commands, readback=reports[-1], retries=retries))
        if machine.fault or machine.reset_count != 1:
            raise ValueError('MCU fault or reset')
        if strict and (not machine.strict or any(not v['note'] for v in machine.violations())):
            raise ValueError('strict chip violation')
        return dict(strict=strict, sha256=digest(image), topic=subs[0], initial=initial, rounds=rounds,
                    resets=machine.reset_count, fault=machine.fault,
                    **(dict(violations=machine.violations()) if strict or trace else {}),
                    **(dict(dispatch=dispatch, words=words) if trace else {}))
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--trace', action='store_true', help='record live command dispatch and session RAM')
    parser.add_argument('--retry-grid', action='store_true',
                        help='retry each unconfirmed grid setter once after a fresh readback')
    parser.add_argument('--strict', action='store_true')
    parser.add_argument('--retry-unconfirmed', action='store_true',
                        help='repeat only mismatched setters once after fresh readback in simulation')
    args = parser.parse_args()
    print(json.dumps(trial(args.bundle, args.trace, args.retry_grid, args.strict, args.retry_unconfirmed), indent=2))
