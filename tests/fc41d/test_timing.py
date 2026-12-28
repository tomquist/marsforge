"""Normal operation of the on-demand builds, including an MQTT reconnect."""
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import differential, relay


class Timing(unittest.TestCase):
    def check_radio(self, report):
        for side in ('stock', 'candidate'):
            self.assertTrue(report[side]['strict'])
        self.assertEqual(report['comparison']['pairs'], 700)
        self.assertEqual(report['gpio_tolerance_s'], 0.1)
        self.assertEqual(report['pins'], differential.pin_deltas(
            report['stock']['edges'], report['candidate']['edges']))
        self.assertEqual(report['pins']['PB14']['stock'], 15)
        self.assertEqual(report['candidate']['subscriptions'], report['stock']['subscriptions'])
        self.assertEqual(len(report['candidate']['replies']), 6)
        self.assertTrue(all(pin['within'] for pin in report['pins'].values()))
        self.assertFalse([v for v in report['candidate']['diagnostics'] if v['kind'] == 'uart'])
        self.assertEqual(report['stock']['changed_pages'], report['candidate']['changed_pages'])
        self.assertEqual(report['comparison']['trip_edges']['candidate'],
                         report['comparison']['trip_edges']['stock'])

    def check_run(self, report):
        self.check_radio(report)
        # Keep any stock tick warning visible in the report. It must never
        # excuse a candidate tick failure or a different comparison issue.
        self.assertLessEqual(set(report['issues']), {'stock missing or mistimed plant ticks'})

    def test_captures(self):
        root = Path(__file__).parents[2] / 'verification/fc41d'
        for version, target in [('230', relay.BASIC), ('232', relay.LOCAL)]:
            with self.subTest(version=version):
                report = json.loads((root / f'timing-{version}.json').read_text())
                self.assertEqual(report['stock']['image'], target.sha256)
                self.assertEqual(report['issues'], [] if version == '230' else
                                 ['stock missing or mistimed plant ticks'])
                self.check_run(report)

    def test_downgrade_captures(self):
        root = Path(__file__).parents[2] / 'verification/fc41d'
        for version, side in [('230', 'candidate'), ('232', 'stock')]:
            with self.subTest(version=version):
                path = root / f'downgrade-timing-{version}.json'
                report = json.loads(path.read_text())
                self.check_radio(report)
                self.assertEqual(report['status'], 'review')
                self.assertEqual(report['issues'], [side + ' missing or mistimed plant ticks'])

    @unittest.skipUnless(os.getenv('FC41D_TIMING'), 'opt-in paired strict Marsemu runs')
    def test_live(self):
        image = Path(os.environ['FC41D_TARGET']).read_bytes()
        for name in ('B2500_V230', 'B2500_STOCK'):
            with self.subTest(name=name):
                stock = Path(os.environ[name]).read_bytes()
                candidate, _ = relay.build(stock, image, activation=bytes(range(16)))
                report = differential.analyze(
                    differential.exercise(stock, strict=True),
                    differential.exercise(candidate, strict=True),
                    70, 100, 50, 0, {}, differential.revision())
                self.check_run(report)
