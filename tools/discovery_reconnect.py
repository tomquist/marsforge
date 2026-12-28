"""Disconnect during discovery and check retained announcements restart."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from devices.b2500.discovery import entity_count, observation_seconds
from devices.b2500.build import check, read_json
from devices.b2500.clock import body


def run(bundle, strict=False):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    _, image = check(bundle)
    options = read_json(bundle/'manifest.json')['options']
    strict = strict or 'balance_alert_mv' in options
    count = entity_count(options)
    duration = 40 + observation_seconds(options)
    net = Network()
    net.fake_cloud = False
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                      200, body(datetime(2026, 1, 1)))
    device = B2500(image, pv=[300, 300], control_kwargs={'network': net, 'uid': bytes(range(12)), **({'strict': True} if strict else {})})
    events = []

    def record(**data):
        events.append(dict(seconds=round(device.time, 3), **data))

    def drop():
        radio = device.control.fc41d
        if not radio.mqtt[0].connected:
            raise RuntimeError('no live MQTT connection')
        record(event='drop')
        radio._mqtt_drop(radio.mqtt[0], 1)

    try:
        connect_house(device, House({'A': 400}))
        device.control.on('mqtt_subscribe', lambda topic: record(event='sub'))
        device.control.on('mqtt_publish', lambda topic, payload: record(topic=topic, bytes=len(payload)))
        device.sim.after(33, drop)
        device.run(duration)
        machine = device.control.machine
        if machine.fault or machine.reset_count != 1:
            raise RuntimeError('fault or unexpected reset')
        if [r['event'] for r in events if 'event' in r] != ['sub', 'drop', 'sub']:
            raise RuntimeError('expected one reconnect')
        configs = [r for r in events if r.get('topic', '').startswith('homeassistant/')]
        if not 0 < sum(r['seconds'] < 33 for r in configs) < count:
            raise RuntimeError('interruption missed initial discovery')
        if len({r['topic'] for r in configs if r['seconds'] > 33}) != count:
            raise RuntimeError('incomplete rediscovery')
        if strict and any(not v['note'] for v in machine.violations()):
            raise RuntimeError('strict chip violation')
        return dict(strict=strict, image=hashlib.sha256(image).hexdigest(), seconds=duration, resets=0, fault=None, events=events)
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--strict', action='store_true')
    args = parser.parse_args()
    print(json.dumps(run(args.bundle, args.strict), indent=2))
