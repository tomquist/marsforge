"""Exercise both directions of native discovery controls in an isolated Marsemu plant."""
import argparse
import json
from pathlib import Path

from devices.b2500.discovery import entity_count, observation_seconds
from devices.b2500.build import check, digest, read_json
from devices.b2500.discovery import CONTROL_FIELDS, check_control
from devices.b2500.local_json import unpack


def trial(bundle):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network

    _, image = check(bundle)
    options = read_json(bundle / 'manifest.json')['options']
    if not options.get('mqtt_controls'):
        raise ValueError('requires the controls recipe')
    v5 = 'balance_alert_mv' in options
    net = Network(mqtt='offline', http='offline', sockets='offline')
    device = B2500(image, pv=[300, 300], control_kwargs={'uid': bytes(range(12)), 'network': net, **({'strict': True} if v5 else {})})
    configs, subs, reports, rounds = {}, [], [], []
    period = options.get('mqtt_publish_interval_s', 10)

    def publish(topic, payload):
        if topic.startswith('homeassistant/'):
            configs[int(topic.split('/')[3])] = json.loads(payload)
        if topic.startswith('mf/') and topic.endswith('/1'):
            values = unpack(payload.decode() if isinstance(payload, bytes) else payload)
            reports.append((round(device.time, 3), {f: values[f] for f, _ in CONTROL_FIELDS.values()}))

    try:
        connect_house(device, House({'A': 400}))
        device.control.on('mqtt_subscribe', subs.append)
        device.control.on('mqtt_publish', publish)
        device.run(observation_seconds(options))
        if len(subs) != 1 or len(configs) != entity_count(options) or not reports:
            raise ValueError('incomplete discovery')
        ident = subs[0].split('/')[3]
        initial = reports[-1][1]
        changed = {f: (80 if v != 80 else 90) if f == 'do' else 1-v for f, v in initial.items()}
        for target in (changed, initial):
            commands = []
            for key, (field, _) in CONTROL_FIELDS.items():
                cfg = configs[key]
                check_control(cfg, ident, key)
                value = str(target[field])
                if field == 'do':
                    command = cfg['cmd_tpl'].replace('{{value|int}}', value)
                else:
                    command = cfg['pl_on' if value == cfg['stat_on'] else 'pl_off']
                device.control.mqtt_inject(cfg['cmd_t'], command)
                commands.append(command)
                device.run(1)
            count = len(reports)
            device.run(period + 5)
            if len(reports) <= count or reports[-1][1] != target:
                raise ValueError(f'expected {target}, got {reports[-1]} after {commands}')
            rounds.append(dict(commands=commands, readback=reports[-1]))
        machine = device.control.machine
        if machine.fault or machine.reset_count != 1:
            raise ValueError('MCU fault or reset')
        if v5 and any(not v['note'] for v in machine.violations()):
            raise ValueError('strict chip violation')
        return dict(strict=bool(v5), sha256=digest(image), topic=subs[0], initial=initial, rounds=rounds,
                    resets=machine.reset_count, fault=machine.fault)
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    print(json.dumps(trial(parser.parse_args().bundle), indent=2))
