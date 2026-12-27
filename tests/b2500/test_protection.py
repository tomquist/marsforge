"""Guards around the ordering of pack integration and AFE trips."""
from importlib.util import find_spec
import unittest

from tools.protection import analyze


def timeline():
    rows = []
    trips = []
    fets = 3
    for ms in range(10, 8001, 10):
        row = dict(ms=ms, before=trips, fets_before=fets, current_a=3.0 if fets == 3 else 0.0)
        if ms == 1960:
            trips, fets = ['UTC', 'UTD'], 0
        if ms == 5960:
            trips, fets = ['OV'], 1
        if ms in (4960, 7160):
            trips, fets = [], 3
        row.update(after=trips, fets_after=fets)
        rows.append(row)
    return rows


class ProtectionTests(unittest.TestCase):
    def test_onset_and_release(self):
        rows = timeline()
        report = analyze(rows, adaptive=True)
        self.assertEqual(report['issues'], [])
        self.assertEqual(report['blocked_ticks'], {'charge': 420, 'discharge': 300})
        self.assertEqual(report['peak_forbidden_a'], {'charge': 0.0, 'discharge': 0.0})

    def test_first_blocked_tick_and_release_tick_count(self):
        for ms in (1970, 4960, 5970, 7160):
            with self.subTest(ms=ms):
                rows = timeline()
                rows[ms//10 - 1]['current_a'] = 0.005
                report = analyze(rows, adaptive=True)
                self.assertEqual(report['issues'], [f'forbidden charge current at {ms} ms'])

    def test_direction(self):
        rows = timeline()
        rows[199]['current_a'] = -1.0
        rows[599]['current_a'] = -1.0
        report = analyze(rows, adaptive=True)
        self.assertEqual(report['issues'], ['forbidden discharge current at 2000 ms'])

    def test_reverse_flow_requires_gate_direction_and_current(self):
        rows = timeline()
        row = rows[649]
        sense = dict(sconf1=0x40, direction=0x40, mv=-0.3, threshold_mv=0.2)
        row.update(current_a=-0.4, fets_before=3, fets_after=3, sense_before=sense, sense_after=sense)
        result = analyze(rows, adaptive=True)
        self.assertEqual(result['issues'], [])
        self.assertEqual(result['ov_gate_ticks'], [row])
        for bad in [None, dict(sense, direction=0), dict(sense, mv=-0.1), dict(sense, sconf1=0)]:
            row.update(sense_before=bad)
            self.assertIn('charge gate enabled during trip at 6500 ms', analyze(rows, adaptive=True)['issues'])
        row.update(sense_before=sense, current_a=0)
        self.assertIn('charge gate enabled during trip at 6500 ms', analyze(rows, adaptive=True)['issues'])
        row.update(current_a=0.001)
        self.assertIn('forbidden charge current at 6500 ms', analyze(rows, adaptive=True)['issues'])
        row.update(current_a=float('nan'))
        self.assertIn('nonfinite pack current at 6500 ms', analyze(rows, adaptive=True)['issues'])
        row.update(current_a=-0.4, before=['OV', 'UTC'])
        self.assertIn('charge gate enabled during trip at 6500 ms', analyze(rows, adaptive=True)['issues'])

    @unittest.skipUnless(find_spec('marsemu'), 'requires Marsemu')
    def test_reverse_path_in_marsemu(self):
        from devices.b2500.differential import gate_issues, observe_ticks
        from devices.b2500.faultfarm import bench
        from marsemu.plant.b2500 import RSENSE_OHM

        plant = bench()
        plant._layout_pending = False
        plant._schedule = lambda: None
        plant.override('cell4', 4200)
        plant._sense(plant.afe)
        for _ in range(400):
            plant.afe.cycle()
        self.assertEqual(plant.afe.trips, {'OV'})
        for amps, expected in [(0, 1), (-1, 3), (1, 1)]:
            # Exercise the sensor direction latch independently of the
            # actual discharge current supplying standby consumption.
            plant.afe.set_current(amps, RSENSE_OHM)
            with observe_ticks(plant) as ticks:
                plant._tick()
            tick, = ticks
            self.assertEqual(tick['fets_before'], expected)
            self.assertLess(tick['current_a'], 0)
            self.assertEqual(list(gate_issues(tick)), [])

    def test_gate_and_missing_tick(self):
        rows = timeline()
        rows[195]['fets_after'] = 2
        report = analyze(rows, adaptive=True)
        self.assertIn('charge gate enabled during trip at 1960 ms', report['issues'])
        rows = timeline()
        rows.pop(199)
        self.assertTrue(analyze(rows, adaptive=True)['issues'])
        self.assertTrue(analyze([], adaptive=True)['issues'])


class DifferentialTimingTests(unittest.TestCase):
    def test_only_direct_timing_can_clear_onset(self):
        from devices.b2500 import differential as d
        from tests.b2500.test_differential import reading

        ticks = timeline()[194:196]
        for ms, tick in zip((10, 20), ticks):
            tick['ms'] = ms
        sample = dict(reading(0.02), fets=0, trips=['UTC', 'UTD'], i_a=3.0)

        def compare(record):
            return d.compare_samples([record], [record], 0.02, 20, 0)

        self.assertIn('stock charging during AFE trip', compare(sample)['differences'])
        d.annotate(sample, ticks, 20)
        result = compare(sample)
        self.assertEqual(result['differences'], {})
        self.assertEqual(result['integrated_before_trip']['stock'], [ticks[1]])
        repeated = dict(sample, t=0.04, transition_tick=dict(ticks[1], ms=40))
        result = d.compare_samples([sample, repeated], [sample, repeated], 0.04, 20, 0)
        self.assertEqual(result['first_s']['stock charging during AFE trip'], 0.04)
        for mismatch in [dict(i_a=2.9), dict(fets=3), dict(t=0.03), dict(trips=['OV'])]:
            self.assertIn('stock charging during AFE trip', compare(dict(sample, **mismatch))['differences'])

    def test_between_samples(self):
        from devices.b2500 import differential as d

        ticks = timeline()[196:206]
        for i, row in enumerate(ticks):
            row['ms'] = 10 * (i + 1)
        ticks[3]['current_a'] = 0.001
        sample = dict(t=0.1)
        d.annotate(sample, ticks, 100)
        self.assertIn('forbidden charge current', sample['gate_issues'])
        sample = dict(t=0.1)
        d.annotate(sample, ticks[4:], 100)
        self.assertIn('missing or mistimed plant ticks', sample['gate_issues'])


class RecordedProtectionTests(unittest.TestCase):
    def test_v232_evidence(self):
        from tools.protection import EXPECTED, ROOT, read_json
        report = read_json(ROOT/'verification/b2500/protection.json')
        self.assertEqual(set(report['runs']), {'stock', 'local', 'discovery'})
        self.assertEqual(set(report['comparisons']), {'local', 'discovery'})
        self.assertEqual(len({run['image'] for run in report['runs'].values()}), 3)
        for run in report['runs'].values():
            self.assertEqual(run['issues'], [])
            self.assertEqual(run['ticks'], 7000)
            self.assertEqual(run['blocked_ticks'], {'charge': 420, 'discharge': 200})
            self.assertEqual(run['peak_forbidden_a'], {'charge': 0, 'discharge': 0})
            self.assertEqual([tuple(edge) for edge in run['transitions']], EXPECTED)
            for i, mask in [(1, 0), (7, 1)]:
                onset, following = run['windows'][i:i+2]
                self.assertEqual((onset['fets_before'], onset['fets_after']), (3, mask))
                self.assertGreater(onset['current_a'], 0.1)
                self.assertEqual(following['ms'], onset['ms'] + 10)
                self.assertEqual(following['fets_before'], mask)
                self.assertEqual(following['current_a'], 0)
        for result in report['comparisons'].values():
            self.assertEqual(result['pairs'], 700)
            self.assertEqual(result['status'], 'pass')
            self.assertEqual(result['issues'], [])
