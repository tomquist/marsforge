"""Measure CT002 polling over identical windows, independent of load settling."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
from statistics import median

from devices.b2500 import build, differential, profile
from tools.paired import ORIGINAL, ROOT

START, END = 30, 90
PREVIOUS = 'b2332101126ecad7c2e19498af11d736d9736dfc13cc65328a07e1713fbc1bcb'


def run(job):
    from marsemu import B2500, House, configure_self_consumption, connect_house

    name, image, delay, uid = job
    device = B2500(image, pv=[300, 300], control_kwargs={'uid': bytes.fromhex(uid)})
    polls, configs, states = [], set(), {}
    try:
        house = House({'A': 200})
        meter = connect_house(device, house, reply_delay=delay / 1000)
        network = device.control.fc41d.net
        original = network.udp_handler

        def observe(*args):
            before = meter.polls
            result = original(*args)
            if meter.polls != before:
                polls.append(round(device.time * 1000))
            return result

        def publish(topic, payload):
            if topic.startswith('homeassistant/'):
                configs.add(topic)
            if topic.startswith('mf/'):
                states.setdefault(topic.split('/')[-1], []).append(round(device.time * 1000))

        network.udp_handler = observe
        device.control.on('mqtt_publish', publish)
        configure_self_consumption(device)
        for t, watts in [(65, 450), (78, 250)]:
            device.sim.after(t, lambda w=watts: house.loads.update(A=w))
        device.run(END)
        health = device.sim.health()
        if health['resets'] or health['last_fault'] or health['halted']:
            raise RuntimeError(f'{name} MCU health: {health}')
    finally:
        device.close()
    window = [t for t in polls if START * 1000 <= t < END * 1000]
    gaps = [b-a for a, b in zip(window, window[1:])]
    if not gaps:
        raise RuntimeError(f'{name} missing meter traffic')
    return dict(build=name, image=build.digest(image), delay_ms=delay, uid=uid, polls=len(window),
                median_gap_ms=median(gaps), max_gap_ms=max(gaps), times_ms=window,
                configs=len(configs), states_ms=states)


def without_meter(image):
    """Ensure an unanswered meter poll cannot suppress MQTT indefinitely."""
    from marsemu import B2500
    device = B2500(image, pv=[300, 300], control_kwargs={'uid': bytes(range(12))})
    topics = {}
    try:
        def observe(topic, payload):
            topics.setdefault(topic, []).append(round(device.time * 1000))

        device.control.on('mqtt_publish', observe)
        device.run(90)
        health = device.sim.health()
        configs = [t for t in topics if t.startswith('homeassistant/sensor/')]
        states = {t: v for t, v in topics.items() if t.startswith('mf/')}
        if (len(configs) != 29 or len(states) != 3 or min(map(len, states.values())) < 4
                or health['resets'] or health['last_fault'] or health['halted']):
            raise RuntimeError('missing meter interrupted discovery or state')
        return dict(image=build.digest(image), seconds=90, configs=len(configs), states_ms=states,
                    completed_ms=max(topics[t][0] for t in configs))
    finally:
        device.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('--previous', type=Path, help='optional discovery image from c44bd9f')
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--controls', action='store_true', help='also measure the controls recipe')
    parser.add_argument('--uid', default=ORIGINAL[0])
    parser.add_argument('--delay', nargs='+', type=int, default=[0, 150])
    args = parser.parse_args()
    stock = args.stock.read_bytes()
    if build.digest(stock) != profile.STOCK or len(bytes.fromhex(args.uid)) != 12:
        parser.error('requires V232 stock and a 12-byte UID')
    if args.workers < 1 or any(not 0 <= t <= 1000 for t in args.delay):
        parser.error('use a positive worker count and delays of 0 through 1000 ms')
    images = {'stock': stock}
    for name in ('local', 'discovery'):
        images[name] = build.build(stock, build.read_json(ROOT/f'recipes/b2500/{name}.json'))[0]
    if args.controls:
        images['controls'] = build.build(stock, build.read_json(ROOT/'recipes/b2500/controls.json'))[0]
    if args.previous:
        images['previous'] = args.previous.read_bytes()
        if build.digest(images['previous']) != PREVIOUS:
            parser.error('unexpected previous build')
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(run, [(name, image, delay, args.uid)
                                   for delay in args.delay for name, image in images.items()]))
    print(json.dumps(dict(marsemu=differential.revision(), window_s=[START, END], runs=rows,
                          missing_meter=without_meter(images["discovery"])), indent=2))


if __name__ == '__main__':
    main()
