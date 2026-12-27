"""Regression checks on the c6917e9 records. No firmware or private keys needed."""
import json
from pathlib import Path
import unittest

from devices.b2500.balance import issues

DATA = Path(__file__).parents[2] / 'verification/b2500' / 'latest'


class CurrentModel(unittest.TestCase):
    def test_automatic_balance(self):
        report = json.loads((DATA / 'balance.json').read_text())
        self.assertFalse(report['fixture'])
        self.assertFalse(issues(report))
        self.assertFalse(report['balance_writes'])
        self.assertEqual(len(report['samples']), 6)
        for sample in report['samples']:
            self.assertEqual(sample['mode'], 'automatic')
            self.assertEqual(sample['balance_mask'], 0)
            self.assertEqual(sample['effective_mask'], 8)
            currents = sample['bleed_ma']
            self.assertEqual(len(currents), 14)
            self.assertEqual([i for i, current in enumerate(currents) if current], [3])
            self.assertAlmostEqual(currents[3], sample['max_mv'] / 260 * 0.4, delta=0.002)

    def test_radio(self):
        record = json.loads((DATA / 'radio.json').read_text())
        self.assertTrue(record['virtual_ip'])
        self.assertGreater(record['at_count'], 0)
        self.assertEqual((record['auth'], record['dashboard']), (401, 200))
        self.assertEqual(record['mcu'], json.loads((DATA / 'balance.json').read_text())['sha256'])
