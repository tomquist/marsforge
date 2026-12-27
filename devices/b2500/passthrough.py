"""Inspect HMA-1 routing or set one persistent surplus or full-battery flag."""
import argparse
import json
from pathlib import Path
import queue
import re
import time
import threading
from .local_json import as_pairs

from .monitor import decode


def routing(payload):
    """Distinguish a routing preference from observed per-input status bits."""
    try:
        if len(payload) > 4096:
            return None
        text = as_pairs(payload.decode('ascii'))
        group, values = decode(text)
        if group != 'runtime':
            return None
        raw = {}
        for pair in text.strip().split(','):
            key, sep, value = pair.partition('=')
            if not sep or key in raw:
                return None
            raw[key] = value
        if raw['tc_dis'] not in ('0', '1') or raw['fktc'] not in ('0', '1'):
            return None
        if any(not 0 <= int(raw[key]) <= 255 for key in ('p1', 'p2')):
            return None
        return dict(firmware=values['firmware'], soc=values['pe'],
                    surplus='ON' if raw['tc_dis'] == '0' else 'OFF',
                    ct_status=int(raw['c1']), fktc=values['fktc'], input1=values['p1'], input2=values['p2'],
                    measured_pv_w=values['pv'], measured_output_w=values['output'])
    except (ValueError, KeyError):
        return None


def state(payload):
    report = routing(payload)
    return report and report['fktc']


def command(field, target):
    if target not in ('ON', 'OFF'):
        raise ValueError('expected ON or OFF')
    if field == 'fktc':
        return 'cd=38,fktc=' + ('1' if target == 'ON' else '0')
    if field == 'surplus':
        return 'cd=31,touchuan_disa=' + ('0' if target == 'ON' else '1')
    raise ValueError('unknown routing setting')


def change(request, send, target, *, field='fktc', allow_export=False):
    if field == 'surplus' and target == 'ON' and not allow_export:
        raise ValueError('enabling surplus can export power, specify --allow-export')
    pending = command(field, target) if target is not None else None
    current = request()
    if current not in ('ON', 'OFF'):
        raise ValueError(f'firmware did not report {field}')
    print('Observed', field, current, flush=True)
    if pending and target != current:
        send(pending)
        if request() != target:
            raise ValueError('setting unconfirmed, check device before retrying')
        print('Confirmed', field, target, flush=True)
    return current


def simulate(path):
    from marsemu import B2500, House, connect_house
    device = B2500(str(path), pv=[300, 300])
    subscriptions = []
    replies = []

    def receive(topic, payload):
        if subscriptions and topic == subscriptions[0].replace('/App/', '/device/'):
            value = state(bytes(payload))
            if value:
                replies.append(value)

    def send(command):
        device.control.mqtt_inject(subscriptions[0], command)
        device.run(4)

    def request():
        replies.clear()
        send('cd=1')
        return replies[-1] if replies else None

    try:
        connect_house(device, House({'A': 400}))
        device.control.on('mqtt_subscribe', subscriptions.append)
        device.control.on('mqtt_publish', receive)
        device.run(40, until=lambda: bool(subscriptions))
        if not subscriptions:
            raise ValueError('missing command subscription')
        device.run(5)
        original = change(request, send, 'ON')
        if original != 'OFF':
            raise ValueError('unexpected fresh emulator state')
        change(request, send, original)
    finally:
        device.close()


def local(root, device_id, target, port=1883, *, surplus=None, allow_export=False):
    if not 1 <= port <= 65535:
        raise ValueError('invalid broker port')
    if target is not None and surplus is not None:
        raise ValueError("change one setting at a time")
    field = "surplus" if surplus is not None else "fktc"
    if surplus is not None:
        target = surplus
    import paho.mqtt.client as mqtt
    if not re.fullmatch('[a-zA-Z0-9_-]{1,14}', root) or not re.fullmatch('[a-f0-9]{32}', device_id):
        raise ValueError('expected one literal root and a 32-digit lowercase hexadecimal device ID')
    topic = f'{root}/HMA-1/device/{device_id}/ctrl'
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    replies = queue.Queue(maxsize=32)
    subscribed = threading.Event()

    def connected(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe(topic)

    def confirmed(client, userdata, mid, codes, properties):
        if codes and not codes[0].is_failure:
            subscribed.set()

    def receive(client, userdata, message):
        if message.topic == topic and not message.retain:
            value = routing(message.payload)
            if value and not replies.full():
                replies.put((time.monotonic(), value))

    def send(command):
        if not subscribed.is_set():
            raise ValueError('lost broker subscription, check state before retrying')
        result = client.publish(topic.replace('/device/', '/App/'), command, retain=False)
        result.wait_for_publish(timeout=5)
        if not result.is_published():
            raise ValueError('publish timed out')
        if command.startswith(('cd=38,', 'cd=31,')):
            time.sleep(2)

    def request():
        start = time.monotonic()
        send('cd=1')
        while True:
            timestamp, value = replies.get(timeout=max(0, 15 - (time.monotonic() - start)))
            if timestamp >= start:
                print(json.dumps(value), flush=True)
                if target is not None and value['firmware'] not in ('V230.7', 'V232.2'):
                    raise ValueError('writes require V230.7 or V232.2 telemetry')
                return value[field]

    client.on_disconnect = lambda *_: subscribed.clear()
    client.on_message = receive
    client.on_connect = connected
    client.on_subscribe = confirmed
    client.connect('127.0.0.1', port)
    client.loop_start()
    try:
        if not subscribed.wait(10):
            raise ValueError('subscription failed')
        return change(request, send, target, field=field, allow_export=allow_export)
    finally:
        client.disconnect()
        client.loop_stop()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_subparsers(dest='mode', required=True)
    mode.add_parser('simulate').add_argument('image', type=Path)
    broker = mode.add_parser('local')
    broker.add_argument('root')
    broker.add_argument('device_id')
    setting = broker.add_mutually_exclusive_group()
    setting.add_argument('--set', choices=['ON', 'OFF'], help='set full-battery fktc preference')
    setting.add_argument('--surplus', choices=['ON', 'OFF'], help='set surplus feed-in permission')
    broker.add_argument('--allow-export', action='store_true', help='acknowledge grid export risk')
    broker.add_argument('--port', type=int, default=1883, help='local MQTT broker port')
    args = parser.parse_args()
    try:
        if args.mode == 'simulate':
            simulate(args.image)
        else:
            if args.surplus == 'ON' and not args.allow_export:
                parser.error('--surplus ON requires --allow-export')
            local(args.root, args.device_id, args.set, args.port,
                  surplus=args.surplus, allow_export=args.allow_export)
    except queue.Empty:
        parser.error('no fresh routing report, check device state before retrying')
    except (ImportError, ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
