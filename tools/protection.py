"""Reproduce the V232 differential run and inspect each Marsemu plant tick."""
import argparse
import json
from pathlib import Path

from devices.b2500 import differential
from devices.b2500.build import build, read_json

ROOT = Path(__file__).resolve().parents[1]
# This sequence is specific to differential.EVENTS on V232 at 50% SOC.
EXPECTED = [(44000, ['UTC', 'UTD']), (46000, []), (47000, ['OV']), (49200, [])]


def probe_device(device):
    """Inject paired faults after adaptive load steps. Times relative to entry."""
    plant = device.plant
    if plant.overrides:
        raise ValueError('probe requires a fault-free plant')
    with differential.observe_ticks(plant) as rows:
        for key, value, duration, recovery in [('ntc1', 'open', 3, 2), ('cell4', 3950, 2, 1)]:
            plant.override(key, value)
            try:
                device.run(duration)
            finally:
                plant.override(key)
            device.run(recovery)
    result = analyze(rows, adaptive=True)
    result.pop('windows')
    health = device.sim.health()
    if health['resets'] or health['halted'] or health['last_fault']:
        result['issues'].append('MCU fault, halt or reset')
    return result


def analyze(rows, adaptive=False):
    issues = []
    transitions = []
    blocked = {'charge': 0, 'discharge': 0}
    peak = {'charge': 0.0, 'discharge': 0.0}
    windows = []
    for i, row in enumerate(rows):
        if i and not 9 <= row['ms'] - rows[i-1]['ms'] <= 11:
            issues.append(f"unexpected tick interval at {row['ms']} ms")
        if i and rows[i-1]['after'] != row['before']:
            issues.append('trip changed between ticks')
        if row['before'] != row['after']:
            transitions.append((row['ms'], row['after']))
            windows.extend(rows[max(i - 1, 0):i + 2])
        issues.extend(f"{issue} at {row['ms']} ms" for issue in differential.gate_issues(row))
        for name, trips, _, sign in differential.DIRECTIONS:
            if trips.intersection(row['before']):
                blocked[name] += 1
                peak[name] = max(peak[name], sign * row['current_a'])
    # The AFE evaluates its inputs every 100 ms. At an arbitrary point
    # after meter setup, this can be up to one cycle ahead of a round second.
    expected = [(2000, ['UTC', 'UTD']), (5000, []), (6000, ['OV']), (7200, [])] if adaptive else EXPECTED
    duration = 8000 if adaptive else 70000
    if (len(rows) != duration // 10 or rows[0]['ms'] > 11 or abs(rows[-1]['ms'] - duration) > 11
            or len(transitions) != len(expected)
            or any(t < end - (100 if adaptive else 0) or t > end + 1 or trips != target
                   for (t, trips), (end, target) in zip(transitions, expected))):
        issues.append('incomplete or unexpected protection timeline')
    result = dict(ticks=len(rows), transitions=transitions, blocked_ticks=blocked,
                  peak_forbidden_a=peak, windows=windows, issues=issues)
    enabled = [row for row in rows if 'sense_before' in row or 'sense_after' in row]
    if enabled:
        result['ov_gate_ticks'] = enabled
    return result


def run(stock, uid):
    """Run one stock reference and compare both firmware recipes to it."""
    revision = differential.revision()
    report = dict(marsemu=revision, uid=uid.hex(), runs={}, comparisons={})
    for name in ('stock', 'local', 'discovery'):
        options = {} if name == 'stock' else read_json(ROOT / f'recipes/b2500/{name}.json')
        image = build(stock, options)[0] if options else stock
        rows = []
        raw = differential.exercise(image, uid=uid, trace=rows)
        result = analyze(rows)
        result['image'] = raw['image']
        result['issues'].extend(differential.health(name, raw, differential.event_plan(70), options))
        report['runs'][name] = result
        if name == 'stock':
            reference = raw
        else:
            paired = differential.analyze(reference, raw, 70, 100, 50, 0, options, revision)
            summary = {k: paired[k] for k in ('status', 'issues', 'command_count_deltas', 'pins')}
            summary.update({k: paired['comparison'][k]
                            for k in ('pairs', 'peaks', 'differences', 'samples_sha256')})
            report['comparisons'][name] = summary
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('--uid', type=bytes.fromhex, default=bytes(range(12)))
    args = parser.parse_args()
    if len(args.uid) != 12:
        parser.error('UID must be exactly 12 bytes')
    report = run(args.stock.read_bytes(), args.uid)
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(any(run['issues'] for key in ('runs', 'comparisons') for run in report[key].values()))


if __name__ == '__main__':
    raise SystemExit(main())
