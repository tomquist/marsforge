"""Accelerated LfpPack and PackStore continuity regression. No MCU or power electronics."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from .differential import revision


def fresh():
    from marsemu.plant.battery import LfpPack
    return [LfpPack(cells_n=14, capacity_ah=ah, soc=soc, spread=0.01, runaway=True)
            for ah, soc in ((50, .5), (35, .9), (50, .1))]


def snapshot(p):
    return [p.temp_c, p.charged_ah, p.discharged_ah, p.soc,
            *[x for cell in p.cells for x in (cell.soc, cell.over, cell.v_rc)]]


def run(days):
    if not 1 <= days <= 365:
        raise ValueError('use 1 through 365 days')
    from marsemu.plant.b2500 import PackStore
    main, resumed = fresh(), fresh()
    totals = [0.0] * len(main)
    start = [p.mean_soc for p in main]
    limited = [dict(charge=0, discharge=0) for _ in main]
    checkpoints = []
    peak_error = 0.0
    low = high = 25.0
    with tempfile.TemporaryDirectory() as folder:
        state = str(Path(folder)/'packs.json')
        for d in range(days):
            # Two sunny days, two days without solar, then moderate weather.
            solar = (330, 330, 0, 0, 180, 190, 160)[d % 7]
            for minute in range(1440):
                hour = minute / 60
                sunlight = max(0, math.sin((hour - 6)*math.pi/12))
                ambient = 16 + 12 * math.sin((hour - 9)*math.pi/12)
                power = sunlight * solar - (220 if 17 <= hour < 22 else 12)
                for i, (p, q) in enumerate(zip(main, resumed)):
                    for battery in (p, q):
                        battery.ambient_c = ambient
                        amps = battery.current_for_power(power)
                        battery.step(60, amps)
                    if snapshot(p) != snapshot(q):
                        raise ValueError(f'pack {i} diverged at day {d+1} minute {minute}')
                    if not all(map(math.isfinite, snapshot(p))) or not 0 <= p.soc <= 1:
                        raise ValueError('nonfinite pack state or SOC outside bounds')
                    if p.current_a == 0 and power != 0:
                        limited[i]['charge' if power > 0 else 'discharge'] += 1
                    totals[i] += p.current_a / 60
                    stored = sum(c.soc + c.over for c in p.cells) / len(p.cells)
                    error = abs((stored - start[i]) * p.capacity_ah - totals[i])
                    peak_error = max(peak_error, error,
                                     abs(p.charged_ah - p.discharged_ah - totals[i]))
                    low, high = min(low, p.temp_c), max(high, p.temp_c)
            PackStore(state, resumed).save()
            resumed = fresh()
            if not PackStore(state, resumed).load():
                raise ValueError('could not reload the pack state')
            if any(snapshot(a) != snapshot(b) for a, b in zip(main, resumed)):
                raise ValueError('pack snapshot mismatch after reload')
            checkpoints.append([round(p.soc*100, 4) for p in main])
    return dict(scope='Marsemu LfpPack and PackStore only', marsemu=revision(),
                days=days, step_s=60, reloads=days, paired_steps=days*1440*len(main),
                daily_soc_percent=checkpoints, peak_charge_error_ah=peak_error,
                zero_current_minutes=limited, temp_range_c=[round(low, 3), round(high, 3)],
                status='pass' if peak_error <= 1e-7 else 'review')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--days', type=int, default=30)
    result = run(parser.parse_args().days)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(result['status'] != 'pass')
