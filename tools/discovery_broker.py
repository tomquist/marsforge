"""One-shot B2500 simulator test with two loopback subscribers and no polling."""
import argparse
import asyncio
from datetime import datetime
import json
from pathlib import Path
import threading

from devices.b2500.discovery import entity_count, observation_seconds
from devices.b2500.build import check, read_json
from devices.b2500.clock import body


def capture(image, seconds, port, count=29, strict=False):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    import paho.mqtt.client as mqtt

    strict = strict or count >= 52
    net = Network(mqtt='broker', broker=('127.0.0.1', port), broker_auth=('', ''),
                  http='offline', sockets='offline')
    net.fake_cloud = False
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                      200, body(datetime(2026, 1, 1)))
    device = B2500(image, pv=[300, 300], control_kwargs={'network': net, 'uid': bytes(range(12)), **({'strict': True} if strict else {})})
    clients, rows = [], []
    complete = threading.Event()
    replayed = set()

    def listen(phase):
        ready = threading.Event()
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        clients.append(client)

        def received(c, userdata, msg):
            rows.append(dict(topic=msg.topic, payload=msg.payload.decode('utf-8'),
                             retain=bool(msg.retain), time=round(device.time, 4), phase=phase))
            if phase == 'late' and msg.retain:
                replayed.add(msg.topic)
                if len(replayed) == count:
                    complete.set()

        def connected(c, userdata, flags, reason, properties):
            if not reason.is_failure:
                c.subscribe([('homeassistant/+/+/+/config', 0), ('mf/#', 0)])

        def subscribed(c, userdata, mid, codes, properties):
            if len(codes) == 2 and not any(code.is_failure for code in codes):
                ready.set()

        client.on_connect = connected
        client.on_subscribe = subscribed
        client.on_message = received
        client.connect('127.0.0.1', port)
        client.loop_start()
        if not ready.wait(5):
            raise RuntimeError('local observer failed to subscribe')

    try:
        connect_house(device, House({'A': 400}))
        listen('live')
        device.run(seconds)
        if device.control.machine.fault or device.control.machine.reset_count != 1:
            raise RuntimeError('MCU fault or reset')
        if strict and any(not v['note'] for v in device.control.machine.violations()):
            raise RuntimeError('strict chip violation')
        listen('late')
        if not complete.wait(5):
            raise RuntimeError('incomplete retained discovery')
    finally:
        for client in clients:
            client.disconnect()
            client.loop_stop()
        device.close()
    live = {r['topic']: r['payload'] for r in rows if r['phase'] == 'live'
            and r['topic'].startswith('homeassistant/')}
    late = {r['topic']: r['payload'] for r in rows if r['phase'] == 'late' and r['retain']}
    states = {r['topic'] for r in rows if r['phase'] == 'live' and r['topic'].startswith('mf/')}
    if live != late or len(live) != count or len(states) != 3:
        raise ValueError('inconsistent configurations or missing states')
    return rows


async def run(bundle, port, strict=False):
    from amqtt.broker import Broker
    _, image = check(bundle)
    options = read_json(bundle / 'manifest.json')['options']
    if not options.get('mqtt_discovery'):
        raise ValueError('requires a discovery bundle')
    broker = Broker({'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                     'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}})
    await broker.start()
    try:
        seconds = observation_seconds(options)
        rows = await asyncio.to_thread(capture, image, seconds, port, entity_count(options), strict)
        print(json.dumps(rows, indent=2))
    finally:
        await broker.shutdown()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--port', type=int, default=28736)
    parser.add_argument('--strict', action='store_true')
    args = parser.parse_args()
    asyncio.run(run(args.bundle, args.port, args.strict))
