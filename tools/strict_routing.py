"""Run identical MQTT commands against stock and Marsforge on unmodified Marsemu."""
import argparse
import json
import sys
from pathlib import Path

from devices.b2500 import build, differential, routing
from devices.b2500.profile.targets import BASIC, TARGETS

PINS = (6, 7, 12, 13, 14, 15)
OPTIONS = dict(mqtt_host='mqtt.home.arpa', power_controls=True)


def workload(soc, pauses, single=False):
    if pauses:
        commands = {35: routing.command(pause_charge=True),
                    42: routing.command(pause_discharge=True),
                    50: routing.command(pause_charge=True, pause_discharge=True),
                    55: routing.command()}
        if not single:
            commands[36] = commands[35]
        return dict(sorted(commands.items()))

    command = routing.command
    return {
        23: command('direct') + 'x',  # malformed suffix
        27: command('direct'),       # export still disabled
        32: 'cd=31,touchuan_disa=0',
        85: command('off'),
        90: command(pause_charge=True),
        97: command(pause_discharge=True),
        104: command(ceiling=soc),
        111: command(reserve=soc),
        118: command(pause_charge=True, pause_discharge=True),
        125: command(),
    }


def run(stock, candidate, soc, *, pauses=False, single=False):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.plant.battery import LfpPack
    basic = TARGETS[build.digest(stock)] is BASIC
    image = build.build(stock, OPTIONS)[0] if candidate else stock
    net = Network(mqtt='offline', http='offline', sockets='offline')
    d = B2500(image, pv=[300, 300], pack=LfpPack(cells_n=14, capacity_ah=50, soc=soc/100),
              control_kwargs=dict(network=net, strict=True, strict_seed=42))
    connect_house(d, House({'A': 400}))
    c = d.control
    cpu = c.machine
    topics, edges, samples = [], [], []
    c.on('mqtt_subscribe', topics.append)
    pins = d.plant.gpiob

    def watch(pin, level):
        if pin in PINS:
            edges.append([round(cpu.clock.seconds, 6), pin, int(level)])

    pins.watchers.append(watch)
    cfg = 0x20008a97 if basic else 0x20008aa3
    commands = workload(soc, pauses, single)
    try:
        for i in range(1, 66 if pauses else 161):
            if i == 150:
                d.plant.override('cell1', 3950)
            d.run(1)
            s = d.status()
            row = dict(t=i, state=cpu.read(cfg+12, 1)[0], surplus=cpu.read(cfg+110, 1)[0] == 0,
                       soc=int.from_bytes(cpu.read(0x2000ac36 if basic else 0x2000ac42, 2), 'little'),
                       pins=[k for k in PINS if pins.pin_out(k)], pv=round(sum(s['pv_w']), 1),
                       output=round(sum(s['out_w']), 1), ac=s['ac_w'], amps=s['i_a'], trips=s['afe_trips'])
            if candidate:
                row['policy'] = list(cpu.read(0x20014000, 7))
            samples.append(row)
            if i % 5 == 0:
                print(row, file=sys.stderr, flush=True)
            if i in commands and (not topics or not c.mqtt_inject(topics[0], commands[i])):
                raise ValueError(f'command delivery failed at {i}')
        return dict(image=build.digest(image), revision=differential.revision(), strict=cpu.strict, seed=42,
                    fault=str(cpu.fault) if cpu.fault else None, resets=cpu.reset_count-1,
                    violations=cpu.violations(), edges=edges, samples=samples, commands=commands)
    finally:
        d.close()



def compare(stock, before, after, soc, pauses, single=False):
    """Check GPIO edges as well as one-second samples. Never infer bypass watts."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def at(result, t):
        return result['samples'][t-1]

    def snapshot(result, times):
        return [at(result, t) for t in times]

    def check_run(result, image):
        require(result['image'] == build.digest(image), 'wrong image')
        require(result['strict'] and not result['fault'] and not result['resets'], 'machine fault')
        require(all(v['note'] for v in result['violations']), 'strict violation')
        require([r['t'] for r in result['samples']] == list(range(1, duration+1)), 'incomplete run')
        require(at(result, 10)['soc'] == soc, 'incorrect charge level')
        high = set()
        for t, pin, enabled in result['edges']:
            if enabled:
                high.add(pin)
            else:
                high.discard(pin)
            require(not (high & {12, 13} and high & {6, 7, 14, 15}), f'switch overlap at {t}')
        return sorted((v['kind'], v['text'], v['pc'], v['count']) for v in result['violations'])

    failures = []
    duration = 65 if pauses else 160
    require(before['revision'] and before['revision'] == after['revision'], 'Marsemu mismatch')
    require(before['seed'] == after['seed'] == 42, 'seed mismatch')
    expected = workload(soc, pauses, single)
    for result in (before, after):
        require({int(k): v for k, v in result['commands'].items()} == expected, 'workload mismatch')
    candidate = build.build(stock, OPTIONS)[0]
    stock_notes = check_run(before, stock)
    notes = check_run(after, candidate)
    require(notes == stock_notes, 'changed strict notes')
    require(not any(pin in (12, 13) and on for _, pin, on in before['edges']), 'stock routed early')
    # Both controllers must start with the same power paths, including while
    # export is forbidden. MPPT timing can shift the sampled watts slightly.
    start = 35 if pauses else 32
    boot = [[edge for edge in result['edges'] if edge[0] <= start] for result in (before, after)]
    require(len(boot[0]) == len(boot[1]) == 4, 'unexpected startup transitions')
    skew = []
    for old, new in zip(*boot):
        require(old[1:] == new[1:], 'startup switch mismatch')
        skew.append(abs(old[0] - new[0]))
    require(max(skew) < 0.001, 'startup switch shifted by at least 1 ms')
    ac_delta = []
    for t in range(5, start + 1):
        a, b = at(before, t), at(after, t)
        require(a['pins'] == b['pins'] and a['state'] == b['state'], f'startup difference at {t}')
        ac_delta.append(abs(a['ac'] - b['ac']))
    require(max(ac_delta) < 10, 'startup output difference')
    require(not any(s['trips'] for r in (before, after) for s in r['samples'][:149]), 'unexpected trip')
    if pauses:
        times = [35, 36, 41, 49, 54, 65]
        a, b = at(after, 41), at(after, 49)
        if a['pins'] != [14, 15] or a['pv'] or a['amps'] >= -1:
            failures.append('Charging was not paused at 41 s')
        require(b['pins'] == [6, 7] and b['output'] == 0 and b['amps'] > 1, 'discharge pause')
        require(not at(after, 54)['pins'], 'simultaneous pause')
        require(at(after, 65)['pins'] == [6, 7, 14, 15], 'release')
    else:
        times = [25, 31, 41, 45, 80, 89, 96, 103, 110, 117, 124, 149, 160]
        require(at(after, 25)['policy'] == [0]*7, 'malformed message changed settings')
        require(at(after, 31)['policy'][:2] == [4, 2] and not at(after, 31)['surplus'], 'export guard')
        require(at(after, 41)['pins'] == [6, 7, 14, 15], 'premature change')
        require(not at(after, 45)['pins'], 'converter shutdown')
        raised = [(t, pin) for t, pin, on in after['edges'] if on and pin in (12, 13)]
        require(sorted(pin for t, pin in raised) == [12, 13], 'unexpected direct switch count')
        direct = min(t for t, pin in raised)
        last_off = max(t for t, pin, on in after['edges'] if not on and pin in (6, 7, 14, 15) and t < direct)
        require(42 <= last_off <= 43 and 30 <= direct-last_off <= 31, 'timing guard')
        for t in range(75, 86):
            row = at(after, t)
            require(row['pins'] == [12, 13] and row['state'] == 2 and row['soc'] == soc, 'direct route')
        require(not set(at(after, 89)['pins']) & {12, 13}, 'direct release')
        for t, mask in ((96, 1), (103, 2), (110, 1), (117, 2), (124, 3), (149, 0)):
            row = at(after, t)
            require(row['policy'][0] == mask, f'unexpected policy at {t}')
            require(not (mask & 1 and set(row['pins']) & {6, 7}), 'charging still on')
            require(not (mask & 2 and set(row['pins']) & {14, 15}), 'discharge still on')
        require(at(after, 110)['policy'][5] == 1 and at(after, 117)['policy'][5] == 2, 'SOC latches')
        require(at(after, 149)['pins'] == [6, 7, 14, 15], 'restart after release')
        for result in (before, after):
            require(all('OV' in row['trips'] for row in result['samples'][149:]), 'cell protection mismatch')
    return dict(failures=failures, firmware=TARGETS[build.digest(stock)].binding.telemetry.firmware,
                revision=before['revision'], strict=True, seed=42, soc=soc, commands=expected,
                run_seconds=duration, startup_peak_switch_delta_us=round(max(skew)*1e6),
                startup_peak_ac_delta_w=round(max(ac_delta), 1),
                stock=before['image'], candidate=after['image'], bytes=len(candidate),
                stock_notes=stock_notes, candidate_notes=notes, stock_edges=before['edges'],
                candidate_edges=after['edges'], stock_samples=snapshot(before, times),
                candidate_samples=snapshot(after, times))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('role', choices=['stock', 'candidate', 'compare'])
    parser.add_argument('soc', type=int, choices=[35, 76])
    parser.add_argument('--pauses', action='store_true')
    parser.add_argument('--single', action='store_true', help='omit the repeated charge pause in --pauses')
    parser.add_argument('--traces', nargs=2, type=Path, metavar=('BEFORE', 'AFTER'))
    args = parser.parse_args()
    if args.single and not args.pauses:
        parser.error('--single requires --pauses')
    if args.role == 'compare':
        if not args.traces:
            parser.error('compare needs --traces BEFORE AFTER')
        before, after = [json.loads(p.read_bytes()) for p in args.traces]
        report = compare(args.stock.read_bytes(), before, after, args.soc, args.pauses, args.single)
        print(json.dumps(report, indent=2))
        if report['failures']:
            sys.exit(1)
    else:
        print(json.dumps(run(args.stock.read_bytes(), args.role == 'candidate', args.soc, pauses=args.pauses, single=args.single)))
