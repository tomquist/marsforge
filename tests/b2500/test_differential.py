import copy
from pathlib import Path
import tempfile
import unittest

from devices.b2500 import differential as d


def reading(t):
    return dict(t=t, soc=50, ac_w=73, pack_v=46.3, i_a=2, pv_w=300,
                cells=[3308]*14, inputs=[150, 150], dc_w=[40, 40],
                fets=3, balance=0, trips=[], sp=0x20003100, ext=[])


class DifferentialTests(unittest.TestCase):
    def test_planner(self):
        plan = d.event_plan(70)
        self.assertEqual(len(plan), len(d.EVENTS))
        self.assertEqual(d.event_plan(150), plan + [[t+75, k, v] for t, k, v in plan])
        with self.assertRaises(ValueError):
            d.validate(97, 100, 50, 0)
        with self.assertRaises(ValueError):
            d.validate(70, 0, 50, 0)
        d.validate(86400, 100, 50, 2)

    def test_pulse_even_between_samples(self):
        a = [[0.001, 12, 1], [0.002, 12, 0]]
        self.assertFalse(d.pin_deltas(a, [])['PB12']['within'])
        self.assertTrue(d.pin_deltas(a, list(a))['PB12']['within'])
        self.assertFalse(d.pin_deltas(a, [[1.1, 12, 1], [1.2, 12, 0]])['PB12']['within'])
        self.assertFalse(d.pin_deltas(a, [[0.001, 12, 0], [0.002, 12, 1]])['PB12']['within'])

    def test_differences(self):
        a = [reading(1.0), reading(2.0)]
        b = copy.deepcopy(a)
        b[0]['ac_w'] += 21
        b[0]['cells'][7] += 90
        b[1]['fets'] = 1
        b[1]['trips'] = ['OV']
        r = d.compare_samples(iter(a), iter(b), 2, 1000, 0)
        self.assertEqual(r['differences'], {'ac_w': 1, 'cells': 1, 'fets': 1, 'trips': 1,
                                             'candidate charging during AFE trip': 1})
        self.assertEqual(r['first_s']['cells'], 1.0)
        self.assertEqual(r['observed_trips']['candidate'], ['OV'])

    def test_agreement_alone_is_insufficient(self):
        sample = reading(1.0)
        sample['trips'] = ['OV']
        r = d.compare_samples([sample], [sample], 1, 1000, 0)
        self.assertEqual(len(r['differences']), 2)

    def test_truncation(self):
        r = d.compare_samples([reading(1.0)], [], 1, 1000, 0)
        self.assertIn('unpaired samples', r['differences'])
        self.assertIn('truncated run', r['differences'])

    def test_missing_reconnect(self):
        plan = d.event_plan(70)
        record = dict(resets=0, fault=False, halted=False, bad_crc=0,
                      flash_warnings=[], code_intact=True, events=plan,
                      subscriptions=[18], replies=[[24, 'runtime', []], [27, 'cells', []],
                                                    [30, 'electrical', []]])
        self.assertEqual(len(d.health('candidate', record, plan, {})), 2)
        record['subscriptions'].append(50)
        record['replies'].extend([[56, 'runtime', []], [59, 'cells', []], [62, 'electrical', []]])
        self.assertFalse(d.health('candidate', record, plan, {}))
        self.assertTrue(d.health('candidate', record, plan, {'balance_status': True}))
        record.update(strict=True, diagnostics=[dict(kind='uart', note=True,
                                                    text='USART1 lost received bytes during flash')])
        self.assertFalse(d.health('stock', record, plan, {}))
        self.assertEqual(d.health('candidate', record, plan, {}), ['candidate: UART receive overrun'])
        record['diagnostics'].clear()
        record['code_intact'] = False
        self.assertTrue(d.health('candidate', record, plan, {}))

    def test_invalid_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                d.run(Path(tmp))

    def test_extension_fault_and_thermal_balance(self):
        plan = d.event_plan(70, 2)
        self.assertIn([56, "ext1", "off"], plan)
        self.assertIn([64, "ext2", None], plan)
        samples = [reading(float(i)) for i in range(1, 58)]
        for s in samples:
            s['ext'] = [dict(fets=3, i_a=1.5, soc=50, pack_v=46.3)]
        samples[10].update(trips=['UTC'], balance=8, i_a=0)
        record = d.compare_samples(samples, copy.deepcopy(samples), 57, 1000, 1)
        self.assertEqual(record['first_s']['candidate disconnected extension current'], 57)
        self.assertEqual(record['first_s']['stock balancing during thermal trip'], 11)
        self.assertEqual(record['trip_edges']['stock'], [[11, ['UTC']], [12, []]])

    def test_clock_and_stack(self):
        a = reading(1.0)
        b = dict(a, sp=0, t=0.1)
        result = d.compare_samples([a], [b], 1, 1000, 0)
        self.assertEqual(len(result['differences']), 2)

    def test_analysis_is_repeatable(self):
        a = [reading(1.0), reading(2.0)]
        b = copy.deepcopy(a)
        first = d.compare_samples(iter(a), iter(b), 2, 1000, 0)
        second = d.compare_samples(a, b, 2, 1000, 0)
        self.assertEqual(first, second)
        self.assertFalse(first['differences'])
        self.assertNotIn('ext_soc', a[0])
        b[0]['i_a'] += 0.1
        third = d.compare_samples(a, b, 2, 1000, 0)
        self.assertNotEqual(first['samples_sha256']['candidate'], third['samples_sha256']['candidate'])

    def test_soak_input_guard(self):
        from devices.b2500.soak import run
        with self.assertRaises(ValueError):
            run(0)

    def test_recorded_pairs(self):
        from devices.b2500.build import read_json
        data = Path(__file__).parents[2] / 'verification/b2500/v4'
        for name, extensions in [('differential', 0), ('differential-v230', 1)]:
            record = read_json(data / (name + '.json'))
            self.assertEqual(record['status'], 'review')
            self.assertEqual(record['extension_packs'], extensions)
            self.assertEqual(record['comparison']['pairs'], 700)
            self.assertTrue(all(pin['within'] for pin in record['pins'].values()))
            self.assertTrue(record['ov_observed_both'])
            for role in ('stock', 'candidate'):
                self.assertEqual(record[role]['events'], d.event_plan(70, extensions))
                self.assertEqual(record['comparison']['differences'][role + ' charging during AFE trip'], 2)
                samples = record['comparison']['trip_samples'][role]
                for i in [0, 4]:
                    self.assertGreater(samples[i][3], 0)
                    self.assertEqual(samples[i+1][3], 0)
        edges = read_json(data / 'differential-edges.json')
        self.assertEqual(edges['status'], 'pass')
        self.assertTrue(all(case['violations'] == 0 for case in edges['results']))
        soak = read_json(data / 'differential-soak.json')
        self.assertEqual(soak['paired_steps'], 30*24*60*3)
        self.assertLess(soak['peak_charge_error_ah'], 1e-7)
