"""Simulate bounded MQTT grid commands with real MCU dispatch and strict Marsemu."""
import argparse
from datetime import datetime
import json
import sys
from pathlib import Path
from devices.b2500 import build, differential, discovery, local_json
from devices.b2500.clock import body


def trial(bundle):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    _, image = build.check(bundle)
    options = build.read_json(bundle/'manifest.json')['options']
    if not options.get('live_grid'):
        raise ValueError('requires live_grid')
    net = Network(mqtt='offline', http='offline', sockets='offline')
    net.fake_cloud = False
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                      200, body(datetime(2026, 1, 1)))
    device = B2500(image, pv=[300, 300], control_kwargs=dict(network=net, uid=bytes(range(12)),
                                                            strict=True, strict_seed=5))
    cpu = device.control.machine
    subscriptions, readings, commands, configs = [], [], [], {}

    def publication(topic, payload):
        if topic.startswith('homeassistant/'):
            configs[int(topic.split('/')[3])] = json.loads(payload)
        if topic.startswith('mf/') and topic.endswith('/1'):
            data = local_json.unpack(bytes(payload).decode())
            readings.append([round(device.time, 3), data['forge_version'], data['grid_import_w'],
                             data['grid_deadband_w'], data['md'], round(house.grid()['A'], 1)])
            print(readings[-1], file=sys.stderr, flush=True)

    try:
        house = House({'A': 400})
        meter = connect_house(device, house)
        device.control.on('mqtt_subscribe', subscriptions.append)
        device.control.on('mqtt_publish', publication)
        actions = {35: 'cd=27,meter=3,mac=112233445566', 39: 'cd=18,md=1', 43: 'cd=18,md=1',
                   48: 'cd=90,i=65', 51: 'cd=90,d=4', 60: 'cd=90,i=101', 63: 'cd=90,d=16',
                   67: 'cd=90,i=-1', 70: 'cd=90,i=9x', 97: 'cd=90,i=30', 100: 'cd=90,d=0'}
        for second in range(120):
            if second in actions:
                device.control.mqtt_inject(subscriptions[0], actions[second])
            device.run(1)
            if second in actions:
                commands.append([second, actions[second], bytes(cpu.read(0x2000e3a8, 4)).hex()])
                print(commands[-1], file=sys.stderr, flush=True)
        return dict(image=build.digest(image), revision=differential.revision(), strict=cpu.strict,
                    resets=cpu.reset_count-1, fault=str(cpu.fault) if cpu.fault else None,
                    violations=cpu.violations(), subscriptions=subscriptions, configs=len(configs),
                    numbers=[configs.get(k) for k in (56, 57)], commands=commands, readings=readings,
                    polls=meter.polls, trips=sorted(device.plant.afe.trips))
    finally:
        device.close()


def validate(row):
    """Check the supplied recipe's two policy changes and intervening bad inputs."""
    if (not row['strict'] or row['fault'] or row['resets'] or row['trips']
            or any(not v['note'] for v in row['violations']) or not row['polls']):
        raise ValueError('unexpected health or meter finding')
    if row['configs'] != 58 or len(row['numbers']) != 2 or len(row['subscriptions']) != 1:
        raise ValueError('missing discovery or subscription')
    ident = row['subscriptions'][0].split('/')[3]
    for key, config in zip(discovery.GRID_NUMBERS, row['numbers']):
        if not config or config['cmd_t'] != row['subscriptions'][0]:
            raise ValueError('incorrect discovery number')
        discovery.check_control(config, ident, key)
    invalid = [word for t, _, word in row['commands'] if 51 <= t <= 70]
    if len(invalid) != 5 or len(set(invalid)) != 1:
        raise ValueError('malformed commands affected policy or missing observations')
    for start, stop, target, band in [(39, 48, 30, 0), (52, 97, 65, 4), (101, 120, 30, 0)]:
        samples = [r for r in row['readings'] if start <= r[0] < stop]
        if not samples or any(r[1:5] != [6, target, band, 1] for r in samples):
            raise ValueError(f'wrong grid settings at {start}s')
        if start >= 52 and abs(samples[-1][-1] - target) > max(2, band):
            raise ValueError(f'grid failed to track {target} W')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    result = trial(parser.parse_args().bundle)
    print(json.dumps(result, indent=2))
    validate(result)
