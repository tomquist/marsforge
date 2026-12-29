"""Audit host AC warnings against every 10 ms Marsemu plant update."""
import argparse
from hashlib import sha256
import sys
from contextlib import redirect_stdout
import json
import math
from pathlib import Path

from tests.fc41d.test_integrated import Scenario, web
from devices.b2500.differential import LIMITS


def fingerprint(samples):
    # Same serialization as differential.compare_samples, excluding the new observer index.
    digest = sha256()
    for sample in samples:
        row = {k: v for k, v in sample.items() if k != 'index'}
        digest.update((json.dumps(row, sort_keys=True, separators=(',', ':')) + '\n').encode())
    return digest.hexdigest()


def audit(stock, candidate, seconds, focus=None):
    limit = LIMITS['ac_w']
    for side in (stock, candidate):
        if not side['strict'] or len(side['ac']) != seconds*100 or len(side['samples']) != seconds*10:
            raise ValueError('incomplete strict run')
        for i, (t, watts) in enumerate(side['ac'], 1):
            if not math.isfinite(watts) or not abs(t - i/100) < .0005:
                raise ValueError('invalid integration or missing tick')
        for i, sample in enumerate(side['samples'], 1):
            n = sample['index']
            if (not 1 <= n <= len(side['ac']) or sample['t'] != i/10
                    or sample['ac_w'] != side['ac'][n-1][1]):
                raise ValueError('host value does not match last observed tick')
    if stock['radio'] != candidate['radio'] or stock['marsemu'] != candidate['marsemu']:
        raise ValueError('different radio or emulator')
    a, b = stock['ac'], candidate['ac']

    def pair(i, j):
        x, y = a[i-1][1], b[j-1][1]
        return dict(ticks=[i, j], watts=[x, y], delta_w=round(abs(x-y), 1))

    warnings, sensitive = [], []
    for k, (x, y) in enumerate(zip(stock['samples'], candidate['samples']), 1):
        raw = pair(x['index'], y['index'])
        # Counterfactual only. Which nominal deadlines can cross the limit
        # solely by sampling one side before its scheduled update?
        i = k*10
        mixed = [pair(i-1, i), pair(i, i-1)]
        if k/10 == focus or raw['delta_w'] > limit:
            sensitive.append(dict(time_s=k/10, host=raw, aligned=pair(i, i),
                                  previous=pair(i-1, i-1), mixed=mixed,
                                  delay_us=[round((run[i-1][0] - i/100)*1e6, 4) for run in (a, b)]))
        if raw['delta_w'] > limit:
            warnings.append(dict(time_s=k/10, host=raw, aligned=pair(k*10, k*10),
                                 previous=pair(k*10-1, k*10-1)))
    ticks = [pair(i, i) for i in range(1, len(a)+1)]
    return dict(marsemu=stock['marsemu'], radio=stock['radio'], stock=stock['image'],
                candidate=candidate['image'], strict=True, limit_w=limit, warnings=warnings,
                boundary_cases=sensitive,
                host_sha256=[fingerprint(run['samples']) for run in (stock, candidate)],
                aligned_sha256=[fingerprint(run['integrations']['samples']) for run in (stock, candidate)],
                ticks=len(ticks), peak=max(ticks, key=lambda p:p['delta_w']),
                exceedances=[p for p in ticks if p['delta_w'] > limit],
                mean_absolute_w=round(sum(p['delta_w'] for p in ticks)/len(ticks), 3))


class Window(Scenario):
    def controls(self, device, radio):
        # The write tests run after the comparison window and are intentionally excluded.
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('stock', 'candidate', 'radio'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--focus', type=float, help='include the boundary at this host timestamp in seconds')
    args = parser.parse_args()
    if args.focus is not None and args.focus not in {i/10 for i in range(1, web.SECONDS*10+1)}:
        parser.error('focus must be a host sample time in steps of 0.1 seconds')
    runs = []
    for image, patched in [(args.stock, False), (args.candidate, True)]:
        trace = []
        with redirect_stdout(sys.stderr):
            run = web.run(image.read_bytes(), args.radio.read_bytes(), patched,
                          Window() if patched else None, ac_trace=trace)
        run['ac'] = trace
        runs.append(run)
    if runs[0]['image'] == runs[1]['image'] or [
            r['start'] for r in runs[1]['requests'] if r['valid']] != list(web.REQUESTS):
        raise ValueError('expected different images and a complete browser workload')
    report = audit(*runs, web.SECONDS, args.focus)
    print(json.dumps(report, indent=2))
    return bool(report['exceedances'] or report['warnings'])


if __name__ == '__main__':
    raise SystemExit(main())
