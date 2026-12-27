"""Poll a single HMA-1 through a loopback broker and publish HA discovery."""
import argparse
import json
import queue
import re
import threading
import time

from .monitor import decode, publications, server

QUERIES = {'runtime': 'cd=1', 'cells': 'cd=13', 'electrical': 'cd=16', 'diagnosis': 'cd=28'}


def run(root, device_id, name, interval=60, once=False, web=None, port=1883, diagnosis=False):
    import paho.mqtt.client as mqtt
    if not re.fullmatch('[a-zA-Z0-9_-]{1,14}', root) or not re.fullmatch('[a-f0-9]{32}', device_id):
        raise ValueError('invalid root or HMA-1 device ID')
    if not re.fullmatch('[a-z0-9_]{1,48}', name) or not 30 <= interval <= 150:
        raise ValueError('expected lowercase discovery ID and 30..150 second interval')
    topic = f'{root}/HMA-1/device/{device_id}/ctrl'
    commands = topic.replace('/device/', '/App/')
    inbox = queue.Queue(maxsize=64)
    ready = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    reports = {}
    announced = set()
    reannounce = threading.Event()

    def connect(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            client.subscribe(topic)

    def subscribed(client, userdata, mid, codes, properties):
        if codes and not codes[0].is_failure:
            reannounce.set()
            ready.set()

    def receive(client, userdata, msg):
        if msg.topic != topic or msg.retain or len(msg.payload) > 4096:
            return
        try:
            inbox.put_nowait((time.monotonic(), *decode(msg.payload.decode('ascii'))))
        except (ValueError, queue.Full):
            pass

    def send(destination, data, retain=False):
        result = client.publish(destination, data, qos=1 if retain else 0, retain=retain)
        result.wait_for_publish(timeout=5)
        if not result.is_published():
            raise RuntimeError('publish timed out')

    client.on_connect = connect
    client.on_subscribe = subscribed
    client.on_message = receive
    client.on_disconnect = lambda *_: ready.clear()
    dashboard = server(web, reports) if web else None
    if dashboard:
        threading.Thread(target=dashboard.serve_forever, daemon=True).start()
    try:
        client.connect('127.0.0.1', port)
        client.loop_start()
        while True:
            if not ready.wait(30):
                raise RuntimeError('local broker unavailable or subscription denied')
            cycle = time.monotonic()
            for group, command in QUERIES.items():
                if group == 'diagnosis' and not diagnosis:
                    continue
                start = time.monotonic()
                send(commands, command)
                while True:
                    try:
                        timestamp, received, values = inbox.get(timeout=max(0, start+12-time.monotonic()))
                    except queue.Empty:
                        if once:
                            raise RuntimeError(f'missing {group} report') from None
                        print(f'{group} timed out', flush=True)
                        break
                    if timestamp >= start and group == received:
                        reports[group] = timestamp, values
                        if reannounce.is_set():
                            announced.clear()
                            reannounce.clear()
                        for dest, obj, retain in publications(name, group, values, announced):
                            send(dest, json.dumps(obj), retain)
                        print(group, json.dumps(values), flush=True)
                        break
                time.sleep(2)
            if once:
                return
            time.sleep(max(0, cycle + interval - time.monotonic()))
    finally:
        client.disconnect()
        client.loop_stop()
        if dashboard:
            dashboard.shutdown()
            dashboard.server_close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root')
    parser.add_argument('device_id')
    parser.add_argument('name')
    parser.add_argument('--interval', type=int, default=60)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--web', type=int)
    parser.add_argument('--port', type=int, default=1883)
    parser.add_argument('--diagnosis', action='store_true')
    try:
        run(**vars(parser.parse_args()))
    except KeyboardInterrupt:
        pass
    except (ImportError, ValueError, RuntimeError, OSError) as exc:
        parser.error(str(exc))
