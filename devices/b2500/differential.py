"""Paired, deterministic B2500 MCU and plant runs in offline Marsemu."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from unittest.mock import patch
from itertools import zip_longest
import hashlib
import json
import math
import subprocess
import tempfile
from pathlib import Path
import sys
from .local_json import as_pairs

from .build import build, check, digest, read_json

# Times in simulated seconds. State changes apply to the following interval.
EVENTS = {
    27: ('pv', [0, 0]), 29: ('pv', [300, 300]),
    30: ('load', 780), 32: ('load', 400),
    33: ('inverter1', 'off'), 35: ('inverter1', None),
    36: ('mqtt', 'drop'),
    38: ('afe', 'bad_crc'), 40: ('afe', None),
    42: ('ntc1', 'open'), 44: ('ntc1', None),
    46: ('cell4', 3950), 49: ('cell4', None),
    51: ('heatsink0', 4095), 54: ('heatsink0', None),
}
PINS = (6, 7, 12, 13, 14, 15)


CHARGE_TRIPS = {'OV', 'OTC', 'UTC', 'OCC'}
DISCHARGE_TRIPS = {'UV', 'OTD', 'UTD', 'OCD1', 'OCD2', 'SC'}
DIRECTIONS = (('charge', CHARGE_TRIPS, 2, 1), ('discharge', DISCHARGE_TRIPS, 1, -1))


@contextmanager
def observe_ticks(plant, after=None):
    """Observe Marsemu's 10 ms plant integration before and after the AFE cycle."""
    # _read_refs and _refresh_adc bookend B2500Plant._tick in c6917e9.
    # An already booted plant has a scheduled bound _tick, so intercept
    # these instance methods instead of replacing that scheduled callback.
    before_tick, after_tick = plant._read_refs, plant._refresh_adc
    rows = []
    start = plant.m.clock.ms

    def witness(row, phase):
        # Sh367309._update_fets may force the charge MOSFET on during
        # discharge. Preserve the AFE's *sampled* direction separately
        # from the pack current actually integrated in this interval.
        if row[phase] == ['OV'] and row['fets_' + phase] & 2:
            afe = plant.afe
            row['sense_' + phase] = dict(sconf1=afe.regs[0], direction=afe._dir,
                                          mv=afe._sense_mv, threshold_mv=1000 * afe.state_v)

    def begin():
        rows.append(dict(ms=round(plant.m.clock.ms - start), before=sorted(plant.afe.trips),
                         fets_before=plant.afe.fets()))
        witness(rows[-1], "before")
        before_tick()

    def end():
        after_tick()
        # Sensor overrides refresh the ADC outside _tick too.
        if rows and 'after' not in rows[-1]:
            rows[-1].update(after=sorted(plant.afe.trips), fets_after=plant.afe.fets(),
                            current_a=plant.pack.current_a)
            witness(rows[-1], "after")
            if after is not None:
                after(rows[-1])

    with patch.object(plant, '_read_refs', begin), patch.object(plant, '_refresh_adc', end):
        yield rows


def reverse_discharge(row, phase):
    """Require independent evidence of ENMOS and actual reverse power flow."""
    sense = row.get('sense_' + phase)
    return bool(sense and row[phase] == ['OV'] and row['fets_' + phase] == 3
                and sense['sconf1'] & 0x40 and sense['direction'] == 0x40
                and sense['mv'] < -sense['threshold_mv'] < 0 and row['current_a'] < 0)


def gate_issues(row):
    """Evaluate the exact current used for integration, including release ticks."""
    if not math.isfinite(row['current_a']):
        yield 'nonfinite pack current'
    for name, trips, bit, sign in DIRECTIONS:
        active = trips.intersection(row['before'])
        for phase in ('before', 'after'):
            if trips.intersection(row[phase]) and row['fets_' + phase] & bit:
                if bit == 2 and reverse_discharge(row, phase):
                    continue
                yield f'{name} gate enabled during trip'
                break
        if sign * row['current_a'] > 0 and (active or not row['fets_before'] & bit):
            yield f'forbidden {name} current'


def annotate(sample, ticks, period):
    """Keep only transitions and failures in the streamed sample record."""
    issues = sorted({problem for row in ticks for problem in gate_issues(row)})
    first = round(sample['t'] * 1000) - period + 10
    if len(ticks) != period // 10 or any(r['ms'] != first + i*10 for i, r in enumerate(ticks)):
        issues.append('missing or mistimed plant ticks')
    elif ticks[-1]['before'] != ticks[-1]['after']:
        sample['transition_tick'] = ticks[-1]
    reverse = [r for r in ticks if 'sense_before' in r or 'sense_after' in r]
    if reverse:
        sample['ov_gate_ticks'] = reverse
    if issues:
        sample['gate_issues'] = issues


def verified_onset(sample, trips, bit):
    """No grace period. Only a directly observed open-to-blocked edge qualifies."""
    row = sample.get('transition_tick')
    return (row and not sample.get('gate_issues') and not trips.intersection(row['before'])
            and row['fets_before'] & bit and not row['fets_after'] & bit
            and row['after'] == sample['trips'] and row['fets_after'] == sample['fets']
            and row['ms'] == round(sample['t'] * 1000)
            and round(row['current_a'], 2) == sample['i_a'])


def exercise(image, seconds=70, period=100, soc=50, ext=0, sink=None, uid=bytes(range(12)), trace=None, *, strict=False, aligned=None):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.plant.battery import LfpPack
    device = B2500(image, pv=[300, 300], extension_packs=ext,
                   pack=LfpPack(cells_n=14, capacity_ah=50, soc=soc / 100),
                   control_kwargs=dict(network=Network(http='offline', mqtt='offline', sockets='offline'),
                                       uid=uid, strict=strict))
    control = device.control
    cpu = control.machine
    module = control.fc41d
    house = House({'A': 400})
    times, replies, edges, samples, injected, commands = [], [], [], [], [], Counter()
    timeline = schedule(ext)
    baseline = cpu.flash_bytes()

    def subscribe(topic):
        times.append(round(device.time, 3))
        for delay, cmd in ((6, 'cd=1'), (9, 'cd=13'), (12, 'cd=16')):
            device.sim.after(delay, lambda cmd=cmd: control.mqtt_inject(topic, cmd))

    def publish(topic, payload):
        if '/device/' in topic:
            try:
                line = as_pairs(bytes(payload).decode("ascii")).encode("ascii")
            except ValueError:
                return
            d = dict(pair.split(b'=', 1) for pair in line.split(b',') if b'=' in pair)
            group = ('runtime' if b'pe' in d else 'cells' if b'a0' in d and b'ad' in d else
                     'electrical' if b'bv' in d and b'bc' in d else None)
            if group:
                replies.append([round(device.time, 3), group,
                                sorted(k.decode() for k in (b'bal', b'bstat', b'ntc1', b'ntc2') if k in d)])

    def edge(pin, level):
        if pin in PINS:
            edges.append([round(cpu.clock.seconds, 6), pin, level])

    def command(cmd):
        if isinstance(cmd, str) and cmd.startswith('AT+'):
            prefix = cmd.split('=', 1)[0].split('?', 1)[0]
            if prefix[3:].isalnum() and len(prefix) <= 24:
                commands[prefix] += 1

    def apply(t, key, val):
        if key == 'mqtt':
            if not module.mqtt[0].connected:
                return
            module._mqtt_drop(module.mqtt[0], 1)
        elif key == 'pv':
            device.set_pv(val)
        elif key == 'load':
            house.loads['A'] = val
        else:
            device.plant.override(key, val)
        injected.append([t, key, val])

    try:
        connect_house(device, house)
        control.on('mqtt_subscribe', subscribe)
        control.on('mqtt_publish', publish)
        control.on('at', command)
        device.plant.gpiob.watchers.append(edge)
        with observe_ticks(device.plant, aligned.bind(device) if aligned else None) as rows:
            for tick in range(1, seconds * 1000 // period + 1):
                device.run(period / 1000)
                s = device.status()
                mv = s['cells_mv']
                samples.append(dict(t=s['t'], soc=s['soc'], pack_v=s['pack_v'], ac_w=s['ac_w'],
                                    i_a=s['i_a'], pv_w=round(sum(s['pv_w']), 2),
                                    low_mv=min(mv), high_mv=max(mv), trips=s['afe_trips'],
                                    fets=s['fets'], balance=s['afe']['balance'], sp=cpu.reg('sp'),
                                    ext=s.get('ext', []), cells=mv,
                                    dc_w=s['out_w'], inputs=s['pv_w']))
                annotate(samples[-1], rows, period)
                if trace is not None:
                    trace.extend(rows)
                rows.clear()
                if sink is not None:
                    print(json.dumps(samples.pop(), separators=(',', ':'), allow_nan=False), file=sink)
                if s['halted'] or s['last_fault'] or s['resets']:
                    break
                if (tick * period) % 1000 == 0:
                    t = tick * period // 1000
                    second = t % 75
                    if second in timeline:
                        apply(t, *timeline[second])
                    if t % 10 == 0:
                        print(digest(image)[:8], t, 'simulated seconds', file=sys.stderr, flush=True)
            if aligned and not s["halted"]:
                aligned.finish(seconds)
        end = cpu.flash_bytes()
        pages = [hex(i) for i in range(0, len(end), 2048) if baseline[i:i+2048] != end[i:i+2048]]
        return dict(image=digest(image), samples=samples, edges=edges, subscriptions=times,
                    replies=replies, commands=dict(commands), events=injected, changed_pages=pages,
                    flash_warnings=sorted(cpu.bus.get('FLASH')._warned), code_intact=baseline[:len(image)] == end[:len(image)],
                    resets=s['resets'], fault=bool(s['last_fault']), halted=bool(s['halted']),
                    bad_crc=s['afe']['bad_crc'], cpi=cpu.cpi,
                    **(dict(strict=cpu.strict, diagnostics=cpu.violations()) if strict else {}))
    finally:
        device.close()


# Numerical regression tolerances for this emulator. No hardware limits implied.
LIMITS = dict(ac_w=20, i_a=0.6, pack_v=0.3, soc=0.2, pv_w=30, cells=30,
              dc_w=20, inputs=30, ext_soc=0.2, ext_pack_v=0.3, ext_i_a=0.6)
EXACT = ('trips', 'fets', 'balance', 'ext_fets')
PIN_TOLERANCE = 0.1


def summary(raw):
    return {k: v for k, v in raw.items() if k != 'samples'}


def schedule(ext):
    timeline = EVENTS.copy()
    for pack in range(ext):
        t = 56 + 5 * pack
        timeline[t] = (f'ext{pack + 1}', 'off')
        timeline[t + 3] = (f'ext{pack + 1}', None)
    return timeline


def event_plan(seconds, ext=0):
    return [[start + t, k, v] for start in range(0, seconds, 75)
            for t, (k, v) in sorted(schedule(ext).items()) if start + t <= seconds]


def health(side, record, plan, options):
    problems = []
    if any(record[k] for k in ('resets', 'fault', 'halted', 'bad_crc', 'flash_warnings')):
        problems.append('MCU, AFE or flash diagnostic raised')
    if 'strict' in record and (not record['strict'] or
                               any(not item.get('note') for item in record['diagnostics'])):
        problems.append('strict MCU diagnostic raised')
    # Marsemu reports flash-induced overruns as informational even when
    # a whole reply is lost. Preserve stock notes as baseline evidence.
    if side == 'candidate' and any(v['kind'] == 'uart' and 'lost received bytes' in v['text']
                                   for v in record.get('diagnostics', ())):
        problems.append('UART receive overrun')
    if not record['code_intact']:
        problems.append('distribution bytes changed')
    if record['events'] != plan:
        problems.append('scenario incomplete')
    # The offline control session must return after *each* forced disconnect.
    drops = [t for t, key, value in plan if key == 'mqtt']
    for start, finish in zip([0] + drops, drops + [math.inf]):
        subscriptions = [t for t in record['subscriptions'] if start < t < finish]
        if not subscriptions or subscriptions[0] - start > 27:
            problems.append(f'no timely MQTT subscription after {start}s')
        required = {'runtime', 'electrical', 'cells'}
        observed = {group for t, group, _ in record['replies']
                    if subscriptions and subscriptions[0] < t < finish}
        if required - observed:
            problems.append(f"missing {', '.join(sorted(required - observed))} after {start}s")
    if options.get('balance_status'):
        if not any(group == 'cells' and {'bal', 'bstat'} <= set(keys)
                   for t, group, keys in record['replies']):
            problems.append('missing balance fields')
    if options.get('heatsink_adc'):
        if not any(group == 'electrical' and {'ntc1', 'ntc2'} <= set(keys)
                   for t, group, keys in record['replies']):
            problems.append('missing heatsink fields')
    return [side + ': ' + p for p in problems]


def pin_deltas(a, b):
    """Match transition polarity and order on each pin, including narrow pulses."""
    result = {}
    for pin in PINS:
        left, right = [[(t, level) for t, p, level in edges if p == pin] for edges in (a, b)]
        pairs = list(zip(left, right))
        same = len(left) == len(right) and all(u[1] == v[1] for u, v in pairs)
        delta = max((abs(u[0] - v[0]) for u, v in pairs), default=0)
        result[f'PB{pin}'] = dict(stock=len(left), candidate=len(right), sequence_match=same,
                                  peak_s=round(delta, 6), within=same and delta <= PIN_TOLERANCE)
    return result


def metric(sample, name):
    if name.startswith('ext_'):
        return [p[name[4:]] for p in sample['ext']]
    return sample[name]


def compare_samples(left, right, seconds, period, ext):
    """Reduce sample streams without holding a soak run in memory."""
    peaks = {k: 0.0 for k in LIMITS}
    count = 0
    first = {}
    totals = Counter()
    trip_edges = {'stock': [], 'candidate': []}
    last = {'stock': [], 'candidate': []}
    seen = {'stock': set(), 'candidate': set()}
    histories = {name: hashlib.sha256() for name in seen}
    trip_samples = {name: [] for name in seen}
    previous_trip = {name: False for name in seen}
    onset = {name: [] for name in seen}
    span = {role: dict(low=None, high=None) for role in seen}
    checkpoints = []

    def mismatch(label, t):
        first.setdefault(label, t)
        totals[label] += 1

    for idx, (stock, candidate) in enumerate(zip_longest(left, right), start=1):
        t = round(idx * period / 1000, 3)
        if stock is None or candidate is None:
            mismatch('unpaired samples', t)
            break
        count = idx
        for role, s in (('stock', stock), ('candidate', candidate)):
            if s['t'] != t:
                mismatch(role + ' sample timing', t)
            if len(s['cells']) != 14 or len(s['ext']) != ext:
                mismatch(role + ' pack topology', t)
            histories[role].update((json.dumps(s, sort_keys=True, separators=(',', ':')) + '\n').encode())
            seen[role].update(s['trips'])
            # Keep neighboring current samples with the AFE state so a
            # same-tick transition can be distinguished from sustained flow.
            edge = s['trips'] != last[role]
            if t <= 75 and (edge or previous_trip[role]):
                trip_samples[role].append([t, s['trips'], s['fets'], s['i_a']])
            previous_trip[role] = edge
            if s['trips'] != last[role]:
                last[role] = s['trips']
                trip_edges[role].append([t, s['trips']])
            if not (0x20000000 <= s['sp'] <= 0x20024000) or s['sp'] % 4:
                mismatch(role + ' sampled SP outside aligned N32 SRAM', t)
            if s['balance'] and set(s['trips']) & {'UTC', 'UTD', 'OTC', 'OTD'}:
                mismatch(role + ' balancing during thermal trip', t)
            for i, pack in enumerate(s['ext']):
                start = 56 + 5 * i
                if start < t % 75 <= start + 3 and abs(pack['i_a']) > 0.1:
                    mismatch(role + ' disconnected extension current', t)
            for issue in s.get('gate_issues', []):
                mismatch(role + ' ' + issue, t)
            # Pack integration precedes the AFE cycle in this plant. Preserve
            # strict checks for uninstrumented, mismatched and sustained flow.
            for name, trips, bit, sign in DIRECTIONS:
                if trips.intersection(s['trips']) and sign * s['i_a'] > 0.1:
                    if edge and verified_onset(s, trips, bit):
                        if t <= 75:
                            onset[role].append(s['transition_tick'])
                    else:
                        verb = 'charging' if name == 'charge' else 'discharging'
                        mismatch(f'{role} {verb} during AFE trip', t)
            sp = s['sp']
            r = span[role]
            r['low'] = sp if r['low'] is None else min(r['low'], sp)
            r['high'] = sp if r['high'] is None else max(r['high'], sp)
        for k in EXACT:
            if metric(stock, k) != metric(candidate, k):
                mismatch(k, t)
        for k, limit in LIMITS.items():
            a, b = metric(stock, k), metric(candidate, k)
            if not isinstance(a, list):
                a, b = [a], [b]
            if len(a) != len(b) or not all(math.isfinite(v) for v in a + b):
                mismatch('invalid ' + k, t)
                continue
            delta = max((abs(x - y) for x, y in zip(a, b)), default=0)
            peaks[k] = max(peaks[k], delta)
            if delta > limit + 1e-8:
                mismatch(k, t)
        if t <= 70 and t.is_integer():
            checkpoints.append([t, *[[s[k] for k in ('ac_w', 'i_a', 'fets', 'trips', 'balance')]
                                      for s in (stock, candidate)]])
    if count != seconds * 1000 // period:
        mismatch('truncated run', count * period / 1000)
    return dict(pairs=count, peaks={k: round(v, 5) for k, v in peaks.items()},
                differences=dict(totals), first_s=first, sampled_sp=span,
                observed_trips={k: sorted(v) for k, v in seen.items()},
                trip_edges=trip_edges, trip_samples=trip_samples, integrated_before_trip=onset,
                samples_sha256={k: v.hexdigest() for k, v in histories.items()}, checkpoints=checkpoints)


def analyze(stock, candidate, seconds, period, soc, ext, options, revision):
    plan = event_plan(seconds, ext)
    problems = health('stock', stock, plan, {}) + health('candidate', candidate, plan, options)
    pins = pin_deltas(stock['edges'], candidate['edges'])
    if not all(v['within'] for v in pins.values()):
        problems.append('GPIO transition discrepancy')
    if stock['changed_pages'] != candidate['changed_pages']:
        problems.append('different changed flash pages')
    if stock['cpi'] != candidate['cpi']:
        problems.append('different emulation speed')
    metrics = compare_samples(stock['samples'], candidate['samples'], seconds, period, ext)
    problems.extend(metrics['differences'])
    for role, edges in metrics['trip_edges'].items():
        if edges and edges[-1][1]:
            problems.append(role + ': trip still active at end')
        if not edges:
            problems.append(role + ': no AFE trip observed')
    # The cell offset is a sensor disagreement test. On the default AFE it
    # lies BELOW the OV threshold, so a trip is not a universal expectation.
    ov_seen = all('OV' in trips for trips in metrics['observed_trips'].values())
    command_deltas = {name: candidate['commands'].get(name, 0) - stock['commands'].get(name, 0)
                      for name in sorted(stock['commands'].keys() | candidate['commands'].keys())
                      if stock['commands'].get(name, 0) != candidate['commands'].get(name, 0)}
    return dict(status='review' if problems else 'pass', issues=problems, marsemu=revision,
                command_count_deltas=command_deltas,
                seconds=seconds, period_ms=period, soc=soc, extension_packs=ext, limits=LIMITS,
                ov_observed_both=ov_seen,
                gpio_tolerance_s=PIN_TOLERANCE, pins=pins, comparison=metrics,
                stock=summary(stock), candidate=summary(candidate))


def revision():
    import marsemu
    try:
        return subprocess.check_output(['git', 'rev-parse', 'HEAD'],
                                       cwd=Path(marsemu.__file__).resolve().parents[1],
                                       stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def worker(path, image, config):
    with path.open('x') as out:
        return exercise(image, **config, sink=out)


def validate(seconds, period, soc, ext):
    if seconds < 70 or seconds % 75 not in (0, 70):
        raise ValueError('finish the last fault and recovery window, use 70 or 75 plus multiples of 75 seconds')
    if period not in (20, 50, 100, 200, 500, 1000) or not 0 <= soc <= 100 or ext not in (0, 1, 2):
        raise ValueError('invalid sampling interval, initial SOC or extension count')


def run(bundle, seconds=70, period=100, soc=50, ext=0):
    validate(seconds, period, soc, ext)
    stock, candidate = check(bundle)
    options = read_json(bundle/'manifest.json')['options']
    if build(stock, options)[0] != candidate:
        raise ValueError('bundle changed during validation')
    config = dict(seconds=seconds, period=period, soc=soc, ext=ext)
    with tempfile.TemporaryDirectory() as tmp:
        paths = [Path(tmp)/side for side in ('stock', 'candidate')]
        with ProcessPoolExecutor(max_workers=2) as pool:
            left, right = pool.map(worker, paths, (stock, candidate), (config, config))
        with paths[0].open() as a, paths[1].open() as b:
            left['samples'] = map(json.loads, a)
            right['samples'] = map(json.loads, b)
            return analyze(left, right, seconds, period, soc, ext, options, revision())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--seconds', type=int, default=70)
    parser.add_argument('--period-ms', type=int, default=100)
    parser.add_argument('--soc', type=int, default=50)
    parser.add_argument('--extensions', type=int, default=0)
    args = parser.parse_args()
    try:
        result = run(args.bundle, args.seconds, args.period_ms, args.soc, args.extensions)
    except (ImportError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))
    return int(bool(result['issues']))


if __name__ == '__main__':
    sys.exit(main())
