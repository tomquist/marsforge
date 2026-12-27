from pathlib import Path
import unittest

from devices.b2500.passthrough import change, state


class ControlTests(unittest.TestCase):
    def test_only_runtime(self):
        runtime, cells, electrical = Path(__file__).with_name('lab.txt').read_bytes().splitlines()
        self.assertEqual(state(runtime), 'OFF')
        for payload in (cells, electrical, b'fktc=1', runtime+b',fktc=1'):
            self.assertIsNone(state(payload))

    def test_write_once(self):
        sent = []
        change(lambda: 'OFF', sent.append, 'OFF')
        with self.assertRaises(ValueError):
            change(lambda: None, sent.append, 'ON')
        self.assertFalse(sent)
        with self.assertRaises(ValueError):
            change(lambda: 'OFF', sent.append, 'ON')
        self.assertEqual(sent, ['cd=38,fktc=1'])
        reports = iter(['ON', 'OFF'])
        change(lambda: next(reports), sent.append, 'OFF')
        self.assertEqual(sent[-1], 'cd=38,fktc=0')

    def test_preference_and_actual_flags_are_separate(self):
        from devices.b2500.passthrough import routing
        runtime = Path(__file__).with_name('lab.txt').read_bytes().splitlines()[0]
        report = routing(runtime.replace(b'p1=1', b'p1=3').replace(b'tc_dis=1', b'tc_dis=0'))
        self.assertEqual(report['surplus'], 'ON')
        self.assertEqual(report['fktc'], 'OFF')
        self.assertEqual(report['input1'], 'ON')
        self.assertEqual(report['input2'], 'OFF')
        for bad in (runtime + b',tc_dis=0', runtime.replace(b'tc_dis=1', b'tc_dis=2'),
                    runtime.replace(b'p1=1', b'p1=-1'), runtime.replace(b'vv=232,', b'')):
            self.assertIsNone(routing(bad))

    def test_surplus_inverse_and_guard(self):
        sent = []
        with self.assertRaises(ValueError):
            change(lambda: 'OFF', sent.append, 'ON', field='surplus')
        with self.assertRaises(ValueError):
            change(lambda: 'OFF', sent.append, 'invalid')
        self.assertFalse(sent)
        reports = iter(['OFF', 'ON', 'ON', 'OFF'])
        for target in ('ON', 'OFF'):
            change(lambda: next(reports), sent.append, target, field='surplus',
                   allow_export=target == 'ON')
        self.assertEqual(sent, ['cd=31,touchuan_disa=0', 'cd=31,touchuan_disa=1'])

    def test_scenario_restores_flags(self):
        from devices.b2500.passthrough_lab import STEPS
        from devices.b2500.passthrough import command
        tc, pref = 1, 0
        for stage, field, target, expected_tc, expected_pref in STEPS:
            write = command(field, target)
            if write.startswith('cd=31,touchuan_disa='):
                tc = int(write[-1])
            elif write.startswith('cd=38,fktc='):
                pref = int(write[-1])
            else:
                self.fail(write)
            self.assertEqual((tc, pref), (expected_tc, expected_pref), stage)
        self.assertEqual((tc, pref), (1, 0))

    def test_adaptive_observations(self):
        import json
        from devices.b2500.passthrough_lab import STEPS
        for soc in (50, 100):
            path = Path(__file__).parents[2] / 'verification/b2500' / f'passthrough-{soc}.jsonl'
            trace = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(trace[0]['pe'], soc)
            self.assertEqual(trace[-1]['stage'], 'restore-surplus')
            for i, row in enumerate(trace[1:]):
                stage, _, _, tc, pref = STEPS[i // 3]
                self.assertEqual((row['stage'], row['tc_dis'], row['fktc']), (stage, tc, pref))
                self.assertGreater(row['polls'], trace[i]['polls'])
                self.assertGreater(row['t'], trace[i]['t'])
                self.assertAlmostEqual(row['ac_w'] + row['grid_w'], 200, delta=0.2)
                self.assertEqual((row['p1'] | row['p2']) & 2, 0)
                self.assertEqual(row['pins']['PB12'] | row['pins']['PB13'], 0)
