"""Poll the stock HMA-1 during the controls trial's five-setting round trip."""
import argparse
import json
from pathlib import Path

from devices.b2500.build import digest
from devices.b2500.differential import revision
from devices.b2500.discovery import CONTROL_FIELDS
from devices.b2500.profile.targets import BASIC, LOCAL


def trial(image):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network

    if digest(image) not in (BASIC.sha256, LOCAL.sha256):
        raise ValueError('requires an original HMA-1 image with native controls support')
    network = Network(mqtt='offline', http='offline', sockets='offline')
    device = B2500(image, pv=[300, 300],
                   control_kwargs=dict(network=network, uid=bytes(range(12)), strict=True))
    subs, reports, rounds = [], [], []
    machine = device.control.machine

    def publish(topic, payload):
        if not subs or topic != subs[0].replace('/App/', '/device/'):
            return
        line = bytes(payload).decode('ascii')
        fields = dict(pair.split('=', 1) for pair in line.split(',') if '=' in pair)
        if all(field in fields for field, _ in CONTROL_FIELDS.values()):
            reports.append((round(device.time, 3), {field: int(fields[field])
                                                    for field, _ in CONTROL_FIELDS.values()}))

    def poll(seconds):
        count = len(reports)
        device.control.mqtt_inject(subs[0], 'cd=1')
        device.run(seconds)
        if len(reports) <= count:
            raise ValueError(f'no fresh stock report by {device.time}')
        return reports[-1]

    try:
        connect_house(device, House({'A': 400}))
        device.control.on('mqtt_subscribe', subs.append)
        device.control.on('mqtt_publish', publish)
        device.run(60)
        if len(subs) != 1:
            raise ValueError('missing stock subscription')
        stamp, initial = poll(5)
        changed = {f: (80 if v != 80 else 90) if f == 'do' else 1-v for f, v in initial.items()}
        for target, delay in ((changed, 8), (initial, 9)):
            commands = []
            for field, prefix in CONTROL_FIELDS.values():
                command = prefix + str(target[field])
                device.control.mqtt_inject(subs[0], command)
                commands.append(command)
                device.run(1)
            device.run(delay)
            readback = poll(15 - delay)
            rounds.append(dict(commands=commands, readback=readback, retries=[]))
        if (machine.fault or machine.reset_count != 1 or not machine.strict
                or any(not v['note'] for v in machine.violations())):
            raise ValueError('stock health failure')
        return dict(strict=True, revision=revision(), sha256=digest(image), topic=subs[0],
                    initial=initial, initial_seconds=stamp, rounds=rounds,
                    resets=machine.reset_count, fault=machine.fault, violations=machine.violations())
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    print(json.dumps(trial(parser.parse_args().stock.read_bytes()), indent=2))
