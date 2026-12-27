"""Reproduce the V232 CT002 and protection matrix with identical hardware per row."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
import hashlib
import json
import math
import re
from pathlib import Path

from devices.b2500 import build, differential, meter, profile
from tools.protection import probe_device

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ['f8621cea4503c5895d14a866', '000102030405060708090a0b', '78a1b9efa14ec350ac79eceb']
BUILDS = ['stock', 'local', 'discovery']


def hardware(index):
    if index < len(ORIGINAL):
        return dict(uid=ORIGINAL[index], radio={})
    seed = hashlib.sha256(f'marsforge-v232-{index}'.encode()).digest()
    uid = {3: bytes(12), 4: b'\xff'*12, 5: b'\xff'*4 + bytes(range(8))}.get(index, seed[:12])
    return dict(uid=uid.hex(), radio={kind: (b'\x02' + seed[i:i+5]).hex(':')
                                      for kind, i in [('wifi_mac', 12), ('ble_mac', 17)]})


def exercise(path, name, index):
    from marsemu.fc41d.module import Fc41dConfig
    spec = hardware(index)
    result = dict(index=index, build=name, **spec, samples=[], issues=[])
    try:
        for sample in meter.simulate(path, 'marstek_energy' if name == 'stock' else 'marsforge',
                                     [200, 450, 250], uid=bytes.fromhex(spec['uid']),
                                     radio=Fc41dConfig(**spec['radio']), diagnostics=result,
                                     probe=probe_device, require_discovery=name == 'discovery'):
            result['samples'].append(sample)
        result['issues'].extend(result['protection']['issues'])
    except RuntimeError as error:
        result['issues'].append(str(error))
    if result['resets'] or result['fault'] or result['subscriptions'] != 1:
        result['issues'].append('unexpected MCU reset, fault or subscription count')
    return result


def compare(rows, images, rev, count):
    """Validate identities and compare every step to the same hardware on stock."""
    if set(images) != set(BUILDS) or len(set(images.values())) != 3:
        raise ValueError('need three distinct images')
    runs = {}
    for row in rows:
        key = (row['index'], row['build'])
        expected = hardware(key[0])
        if (key in runs or key[1] not in images or row['image'] != images[key[1]]
                or row['marsemu'] != rev or any(row[k] != v for k, v in expected.items())):
            raise ValueError(f'duplicate or mismatched run {key}')
        runs[key] = row
    if set(runs) != {(i, name) for i in range(count) for name in BUILDS}:
        raise ValueError('missing or extra run')
    comparisons = []
    issues = []
    for i in range(count):
        ref = runs[i, 'stock']
        for name in BUILDS:
            row = runs[i, name]
            failures = list(row['issues'])
            if row['resets'] or row['fault'] or row['subscriptions'] != 1:
                failures.append('MCU health or connection')
            prefix = 'marstek_energy' if name == 'stock' else 'marsforge'
            if (not re.fullmatch(prefix + r'/HMA-1/App/[0-9a-f]{32}/ctrl', row.get('topic', ''))
                    or row['topic'].partition('/')[2] != ref.get('topic', '').partition('/')[2]):
                failures.append('device identity')
            samples = row['samples']
            if ([s['load_w'] for s in samples] != [200, 450, 250]
                    or any(not s['settled'] or abs(s['grid_w']) > 15 or s['polls'] < 1
                           or not 0 < s['elapsed_s'] <= 151 or s['target_import_w'] != 0
                           or not math.isclose(s['ac_w'] + s['grid_w'], s['load_w'], abs_tol=0.11)
                           for s in samples)):
                failures.append('load tracking')
            if name == 'discovery' and (not samples or samples[-1].get('config_topics') != 29
                                        or samples[-1].get('state_topics') != 3):
                failures.append('discovery incomplete')
            gate = row.get('protection')
            if (not gate or gate['issues'] or gate['ticks'] != 800
                    or any(list(differential.gate_issues(t)) for t in gate.get('ov_gate_ticks', []))
                    or [t[1] for t in gate['transitions']] != [['UTC', 'UTD'], [], ['OV'], []]
                    or any(not end - 100 <= t[0] <= end + 1
                           for t, end in zip(gate['transitions'], (2000, 5000, 6000, 7200)))
                    or any(gate['peak_forbidden_a'].values()) or gate['blocked_ticks'] != {'charge': 420, 'discharge': 300}):
                failures.append('protection')
            if name != 'stock' and gate and ref.get('protection'):
                edges = gate['transitions']
                base = ref['protection']['transitions']
                if len(edges) != len(base) or any(t != u or abs(a - b) > 101
                                                  for (a, t), (b, u) in zip(edges, base)):
                    failures.append('protection transitions differ from stock')
            if failures:
                issues.append(dict(index=i, build=name, reasons=failures))
            if name != 'stock' and len(samples) == len(ref['samples']) == 3:
                delta = {k: [round(a[k] - b[k], 2) for a, b in zip(samples, ref['samples'])]
                         for k in ('elapsed_s', 'polls', 'ac_w')}
                comparisons.append(dict(index=i, build=name, delta=delta))
    return dict(marsemu=rev, images=images, devices=count, issues=issues,
                comparisons=comparisons, runs=[runs[key] for key in sorted(runs)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('work', type=Path)
    parser.add_argument('--builds', nargs='+', choices=BUILDS, default=BUILDS)
    parser.add_argument('--resume', action='store_true',
                        help='reuse saved rows from this run only, with unchanged test code')
    parser.add_argument('--count', type=int, default=24)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    stock = args.stock.read_bytes()
    if build.digest(stock) != profile.STOCK or args.count < 1:
        parser.error('requires V232 stock and a positive device count')
    rev = differential.revision()
    if not rev:
        parser.error('install Marsemu from an editable checkout')
    work = args.work
    work.mkdir(parents=True, exist_ok=True)
    jobs = {}
    images = {}
    for name in args.builds:
        image = stock if name == 'stock' else build.build(stock, build.read_json(ROOT/f'recipes/b2500/{name}.json'))[0]
        sha = build.digest(image)
        images[name] = sha
        path = work/f'{sha}.bin'
        if not path.exists():
            path.write_bytes(image)
        elif path.read_bytes() != image:
            parser.error(f'cached image mismatch: {path}')
        for i in range(args.count):
            dest = work/f'{rev}-{sha}-{i}.json'
            jobs[dest] = (path, name, i)
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(exercise, *job): dest for dest, job in sorted(jobs.items(), key=lambda item: item[1][2])
                   if not args.resume or not dest.exists()}
        for future in as_completed(futures):
            dest = futures[future]
            result = future.result()
            result.update(image=jobs[dest][0].stem, marsemu=rev)
            dest.with_suffix('.tmp').write_text(json.dumps(result, allow_nan=False))
            dest.with_suffix('.tmp').replace(dest)
            print(result['index'], result['build'], result['issues'], flush=True)
    rows = [build.read_json(p) for p in jobs]
    if set(args.builds) == set(BUILDS):
        report = compare(rows, images, rev, args.count)
        (work/'report.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n')
        if report['issues']:
            raise SystemExit(1)
    if any(row['issues'] for row in rows):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
