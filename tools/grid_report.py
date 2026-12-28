"""Compare complete stock and local MQTT CT002 strict_matrix directories."""
import argparse
import json
import math
from pathlib import Path
import re

from core.bundles import read_json
from tools.paired import hardware
from tools.strict_comparison import compare

IDS = (0, 1, 2, 6, 7, 8)
WINDOWS = (('before_pairing', 0, 35), ('setup', 35, 55),
           ('load_450', 55, 75), ('load_250', 75, 90))


def window(values):
    export = [max(0, -w) for w in values]
    return dict(export_wh=round(sum(export) / 3600, 6), peak_export_w=max(export),
                export_samples=sum(w > 0 for w in export), peak_import_w=max(0, max(values)))


def metrics(row, target):
    watts = row['grid_w']
    status = row['ct_status']
    # Measure sustained tracking from the last load change, including the time
    # spent in phase detection. A single terminal hit cannot count as settled.
    errors = [abs(w - target) for w in watts[75:]]
    last_bad = max((i for i, err in enumerate(errors, 1) if err > 15), default=0)
    return dict(target_w=target, polls=row['samples'][-1]['polls'], total=window(watts),
                windows={name: window(watts[start:end]) for name, start, end in WINDOWS},
                ct_changes=[[i + 1, v] for i, v in enumerate(status) if i == 0 or v != status[i-1]],
                settled_after_step_s=last_bad + 1 if len(errors) - last_bad >= 5 else None,
                final_10s_mae_w=round(sum(errors[-10:]) / 10, 2),
                final_10s_max_error_w=max(round(e, 2) for e in errors[-10:]),
                final_w=watts[-1])


def validate(row, index, topic_root):
    spec = hardware(index)
    if (row['scenario'] != 'meter' or row['seed'] != index + 5 or row['strict'] is not True
            or row['uid'] != spec['uid'] or row['radio'] != spec['radio']
            or not re.fullmatch('[a-f0-9]{64}', row['image'])
            or not re.fullmatch('[a-f0-9]{40}', row['revision'])):
        raise ValueError('incorrect strict_matrix profile')
    topics = row['subscriptions']
    if (len(topics) != 1
            or not re.fullmatch(topic_root + r'/HMA-1/App/[0-9a-f]{32}/ctrl', topics[0])):
        raise ValueError('unexpected MQTT subscription')
    grid = row['grid_w']
    if (len(grid) != 90 or any(type(w) not in (int, float) or not math.isfinite(w) for w in grid)
            or len(row['ct_status']) != 90
            or any(type(v) is not int or not 0 <= v <= 255 for v in row['ct_status'])):
        raise ValueError('invalid one-second trace')
    if [s['second'] for s in row['samples']] != list(range(5, 91, 5)):
        raise ValueError('missing sample')
    polls = 0
    for sample in row['samples']:
        t = sample['second']
        load = 200 if t <= 55 else 450 if t <= 75 else 250
        if (grid[t-1] != sample['grid_w'] or not math.isclose(grid[t-1] + sample['ac_w'], load, abs_tol=.11)
                or type(sample['polls']) is not int or sample['polls'] < polls
                or not math.isfinite(sample['pack_v'])):
            raise ValueError('inconsistent load, polling or pack data')
        polls = sample['polls']
    if (polls <= row['samples'][-4]['polls'] or not row['readback']
            or not 80 <= row['readback'][-1][0] <= 90 or row['readback'][-1][1:] != ['1', '3']):
        raise ValueError('missing final polls or CT002 adaptive readback')
    return topics[0].split('/')[3]


def report(stock, candidate, ids=IDS, target=30, detail=False, live=False):
    detail = detail or live
    if (not ids or len(ids) != len(set(ids)) or min(ids) < 0
            or type(target) is not int or not 0 <= target <= 100):
        raise ValueError('invalid hardware indices or import target')
    for folder in (stock, candidate):
        if {p.name for p in folder.glob('*.json')} != {f'{i}.json' for i in ids}:
            raise ValueError(f'missing or extra matrix rows in {folder}')
    pairs = []
    for index in ids:
        try:
            a, b = [read_json(folder / f'{index}.json') for folder in (stock, candidate)]
            device = validate(a, index, 'marstek_energy')
            if validate(b, index, 'marsforge') != device:
                raise ValueError('different device subscriptions')
            if set(b['configs']) != {str(i) for i in range(58 if live else 56 if detail else 52)}:
                raise ValueError('unexpected discovery identifiers')
            result = compare(a, b, detail, live)
            identity = {key: result[key] for key in ('stock', 'candidate', 'revision')}
            if not pairs:
                expected = identity
            elif identity != expected:
                raise ValueError('mixed candidate images or Marsemu revisions')
            baseline, local = metrics(a, 0), metrics(b, target)
            pairs.append(dict(index=index, device=device, stock=baseline, candidate=local,
                              poll_delta=local['polls'] - baseline['polls'],
                              export_delta_wh=round(local['total']['export_wh'] - baseline['total']['export_wh'], 6)))
        except (ValueError, KeyError, TypeError, IndexError) as err:
            raise ValueError(f'hardware {index}: {err}') from err
    summary = {}
    for key in ('stock', 'candidate'):
        runs = [p[key] for p in pairs]
        times = [r['settled_after_step_s'] for r in runs if r['settled_after_step_s'] is not None]
        summary[key] = dict(peak_export_w=max(r['total']['peak_export_w'] for r in runs),
                            mean_export_wh=round(sum(r['total']['export_wh'] for r in runs) / len(runs), 6),
                            worst_final_10s_mae_w=max(r['final_10s_mae_w'] for r in runs),
                            unsettled=len(runs) - len(times), slowest_settled_s=max(times, default=None),
                            min_polls=min(r['polls'] for r in runs))
    return dict(**expected, strict=True, identities=len(pairs), devices=len({r['device'] for r in pairs}),
                summary=summary, pairs=pairs)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--detail', action='store_true')
    parser.add_argument('--ids', nargs='+', type=int, default=IDS)
    parser.add_argument('--target', type=int, default=30, help='candidate grid_import_w in watts')
    args = parser.parse_args()
    try:
        print(json.dumps(report(args.stock, args.candidate, args.ids, args.target, args.detail, args.live), indent=2, allow_nan=False))
    except (OSError, ValueError) as error:
        parser.error(str(error))
