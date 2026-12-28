"""Reproducible, offline stock and candidate runs using Marsemu strict mode."""
import argparse
import json
from pathlib import Path
from devices.b2500 import build, differential, local_json


def run(image, scenario, seed, capture=None, hardware=None):
    from marsemu import B2500, House, configure_self_consumption, connect_house
    from marsemu.plant.battery import LfpPack
    from marsemu.fc41d.net import Network
    from marsemu.periph.sh367309 import BALANCEH, BALANCEL
    from devices.b2500.clock import body
    from datetime import datetime

    high = scenario == 'uneven'
    pack = LfpPack(cells_n=14, capacity_ah=50, soc=.95 if high else .5)
    if high:
        pack.cells[3].soc = 1
    uid = bytes(range(12)) if high else bytes.fromhex('f8621cea4503c5895d14a866')
    extra = {}
    if hardware is not None:
        from marsemu.fc41d.module import Fc41dConfig
        uid = bytes.fromhex(hardware['uid'])
        extra['fc41d'] = Fc41dConfig(**hardware['radio'])
    net = Network(mqtt='offline', http='offline', sockets='offline')
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$', 200,
                      body(datetime(2026, 1, 1)))
    device = B2500(image, pack=pack, pv=[300, 300],
                   control_kwargs=dict(network=net, uid=uid, strict=True, strict_seed=seed, **extra))
    cpu = device.control.machine
    afe = device.plant.afe
    samples, configs, cells, writes, subscriptions = [], {}, [], [], []
    events, readback, grid, phases = [], [], [], []
    original = net.mqtt_publish

    def publish(session, topic, payload, qos, retain):
        if topic.startswith(('homeassistant/', 'mf/')):
            events.append((round(device.time, 3), topic, bytes(payload).decode(), bool(retain)))
        if bytes(payload).startswith((b'[1,', b'p1=')):
            fields = dict(p.split('=', 1) for p in local_json.as_pairs(bytes(payload).decode()).split(',') if '=' in p)
            if 'pe' in fields:
                readback.append([round(device.time, 3), fields.get('md'), fields.get('ct_t')])
        if topic.startswith('homeassistant/'):
            if not retain:
                raise ValueError('missing retain flag')
            configs[int(topic.split('/')[3])] = json.loads(payload)['name']
        if topic.startswith('mf/') and topic.endswith('/13'):
            row = json.loads(payload)
            cells.append(dict(t=round(device.time, 3), fields=row[49:], effective=afe.balancing(),
                              spread=max(row[1:15])-min(row[1:15])))
        return original(session, topic, payload, qos, retain)

    def write(reg, value):
        if reg in (BALANCEH, BALANCEL):
            writes.append([round(device.time, 3), reg, value])

    afe.write_hook = write
    net.mqtt_publish = publish
    device.control.on('mqtt_subscribe', subscriptions.append)
    try:
        if not cpu.strict:
            raise RuntimeError('strict mode missing')
        house = House({'A': 400 if high else 200})
        meter = connect_house(device, house)
        if scenario == 'retry':
            configure_self_consumption(device)
        commands = {35: 'cd=27,meter=3,mac=112233445566', 39: 'cd=18,md=1',
                    43: 'cd=18,md=1', 47: 'cd=1', 84: 'cd=1'}
        for t in range(1, (66 if high else 91)):
            if scenario == 'meter' and t-1 in commands:
                device.control.mqtt_inject(subscriptions[0], commands[t-1])
            if not high and t in (56, 76):
                house.loads['A'] = 450 if t == 56 else 250
            device.run(1)
            if hardware is not None:
                grid.append(round(house.grid()['A'], 1))
                phases.append(cpu.read(0x20008aaf, 1)[0])
            if t % 5 == 0:
                samples.append(dict(second=t, grid_w=round(house.grid()['A'], 1), ac_w=round(device.ac_power, 1),
                                    polls=meter.polls, pack_v=round(pack.voltage, 3), mask=afe.balancing(),
                                    trips=sorted(afe.trips)))
        if capture:
            capture.write_text(json.dumps(events, indent=2) + '\n')
        trace = dict(grid_w=grid, ct_status=phases, radio=hardware['radio']) if hardware is not None else {}
        return dict(**trace, readback=readback, image=build.digest(image), revision=differential.revision(), strict=cpu.strict, seed=seed,
                    uid=uid.hex(), scenario=scenario, subscriptions=subscriptions, configs=configs,
                    cells=cells, samples=samples, balance_writes=writes, resets=cpu.reset_count-1,
                    fault=str(cpu.fault) if cpu.fault else None, violations=cpu.violations())
    finally:
        device.close()


def compare(before, after, detail=False, live=False):
    """Compare the same strict workload. Reject mismatched profiles and newly observed faults."""
    detail = detail or live
    from devices.b2500.profile import STOCK
    if before['image'] != STOCK or before['image'] == after['image'] or not before['revision']:
        raise ValueError('requires V232 stock and a distinct candidate with a recorded Marsemu revision')
    for key in ('scenario', 'revision', 'uid', 'seed'):
        if before[key] != after[key]:
            raise ValueError(f'unmatched {key}')
    notes = []
    for row in (before, after):
        if not row['strict'] or row['fault'] or row['resets'] or row['balance_writes']:
            raise ValueError('unexpected MCU state or host balance write')
        if any(not entry['note'] for entry in row['violations']):
            raise ValueError('strict chip violation')
        notes.append(sorted((v['kind'], v['text'], v['pc'], v['count']) for v in row['violations']))
        if any(s['trips'] for s in row['samples']):
            raise ValueError('unexpected protection trip')
    if before['scenario'] == 'meter':
        for row in (before, after):
            if not any(t >= 80 and mode == '1' and meter == '3'
                       for t, mode, meter in row.get('readback', [])):
                raise ValueError('missing final adaptive CT002 readback')
        if len(after['configs']) != (58 if live else 56 if detail else 52):
            raise ValueError('incomplete adaptive meter discovery')
    if notes[0] != notes[1]:
        raise ValueError('strict note changes')
    a, b = before['samples'], after['samples']
    if not a or [r['second'] for r in a] != [r['second'] for r in b]:
        raise ValueError('inconsistent observation windows')
    if not after['cells'] or any(len(c['fields']) != (10 if detail else 6) or c['fields'][4] != c['effective']
                                 for c in after['cells']):
        raise ValueError('balance estimate missing or inconsistent with modeled mask')
    if detail and any(c['fields'][6] or c['fields'][8] - c['fields'][7] != c['spread']
                      or c['fields'][9] != c['effective'].bit_count() for c in after['cells']):
        raise ValueError('inconsistent balance details')
    if any(x['mask'] != y['mask'] for x, y in zip(a, b)):
        raise ValueError('different modeled balance activity')
    return dict(scenario=before['scenario'], stock=before['image'], candidate=after['image'],
                revision=before['revision'], notes=len(notes[0]), strict=True,
                samples=len(a), config_count=len(after['configs']),
                max_pack_delta_v=round(max(abs(x['pack_v'] - y['pack_v']) for x, y in zip(a, b)), 3),
                max_ac_delta_w=round(max(abs(x['ac_w'] - y['ac_w']) for x, y in zip(a, b)), 1),
                polls=[a[-1]['polls'], b[-1]['polls']],
                final_grid_w=[a[-1]['grid_w'], b[-1]['grid_w']])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('scenario', choices=['uneven', 'meter', 'retry'])
    parser.add_argument('--seed', type=int, default=5)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--detail', action='store_true')
    parser.add_argument('--capture', type=Path)
    parser.add_argument('--baseline', type=Path, help='strict stock JSON from the same scenario and seed')
    args = parser.parse_args()
    result = run(args.image.read_bytes(), args.scenario, args.seed, args.capture)
    if args.baseline:
        result['comparison'] = compare(json.loads(args.baseline.read_text()), result, args.detail, args.live)
    print(json.dumps(result, indent=2))
