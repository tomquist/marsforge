from copy import deepcopy
import unittest

from tools.ac_timing import audit


def trace():
    return dict(integrations=dict(samples=[]), strict=True, image='example', radio='radio', marsemu='revision',
                samples=[dict(t=i/10, index=i*10, ac_w=0) for i in range(1, 11)],
                ac=[[i/100, 0] for i in range(1, 101)])


class Timing(unittest.TestCase):
    def test_mixed_boundaries(self):
        a = trace()
        a['ac'][8][1] = 25
        b = deepcopy(a)
        a['samples'][0].update(index=9, ac_w=25)
        record = audit(a, b, 1)
        self.assertEqual(record['warnings'][0]['host']['delta_w'], 25)
        self.assertEqual(record['peak']['delta_w'], 0)

    def test_between_host_samples(self):
        a, b = trace(), trace()
        b['ac'][7][1] = 21
        record = audit(a, b, 1)
        self.assertEqual(record['warnings'], [])
        self.assertEqual(record['exceedances'][0]['ticks'], [8, 8])
        b['ac'].pop()
        with self.assertRaises(ValueError):
            audit(a, b, 1)

    def test_archived_boundaries(self):
        import json
        from pathlib import Path
        folder = Path(__file__).resolve().parents[2] / 'verification/b2500/integrated'
        for v, name in [('230', 'radio'), ('232', 'radio-2024')]:
            raw = json.loads((folder / f'{v}-{name}.json').read_text())
            record = json.loads((folder / f'{v}-ac.json').read_text())
            for key in ('stock', 'candidate'):
                self.assertEqual(raw[key]['image'], record[key])
                self.assertEqual(raw[key]['marsemu'], record['marsemu'])
                self.assertEqual(raw[key]['radio'], record['radio'])
            self.assertTrue(record['strict'])
            self.assertEqual(record['ticks'], raw['seconds'] * 100)
            self.assertEqual(record['exceedances'], [])
            self.assertLessEqual(record['peak']['delta_w'], 20)
            comparison = raw['comparison']
            t = comparison['first_s']['ac_w']
            event = next(e for e in record['boundary_cases'] if e['time_s'] == t)
            self.assertIn(comparison['peaks']['ac_w'], [p['delta_w'] for p in event['mixed']])
            self.assertLessEqual(event['aligned']['delta_w'], 0.4)
            self.assertEqual(event['previous']['delta_w'], 0)
            self.assertEqual(event['host']['delta_w'], comparison['peaks']['ac_w'])
            self.assertNotEqual(*event['host']['ticks'])
            self.assertEqual(record['warnings'][0]['host'], event['host'])
            if v == '230':
                for field, source in [('host_sha256', comparison), ('aligned_sha256', raw['integrations'])]:
                    self.assertEqual(record[field], [source['samples_sha256'][s] for s in ('stock', 'candidate')])
