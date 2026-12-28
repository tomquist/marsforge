"""Strict offline MCU comparisons. Real-radio HTTP tests run separately."""
import argparse
import json
import os
from pathlib import Path
import unittest

from .web_samples import Integrations, compare_ticks
from core.bundles import digest
from devices.b2500 import differential
from devices.b2500.build import checksum
from devices.b2500.profile.targets import TARGETS


def measure(image):
    aligned = Integrations()
    result = differential.exercise(image, strict=True, aligned=aligned)
    result['integrations'] = aligned.data()
    return result


def compare(stock, candidate, baseline=None):
    """Run the standard fault timeline, optionally reusing the exact stock trace."""
    if digest(stock) not in TARGETS or len(candidate) != len(stock) or stock == candidate:
        raise ValueError('expected distinct stock and integrated B2500 images')
    if stock[:0x7000] != candidate[:0x7000] or candidate[0x7004:0x7008] != checksum(candidate):
        raise ValueError('unexpected bootloader or application checksum')
    revision = differential.revision()
    path = Path(baseline) if baseline else None
    if path and path.exists():
        original = json.loads(path.read_text())
        if (not revision or "integrations" not in original or original.pop('marsemu', None) != revision or
                original.get('image') != digest(stock) or not original.get('strict') or
                original.get('events') != differential.event_plan(70) or len(original['samples']) != 700):
            raise ValueError('stock trace does not match this strict scenario')
    else:
        original = measure(stock)
        if path:
            path.write_text(json.dumps(dict(original, marsemu=revision)))
    trial = measure(candidate)
    ticks = compare_ticks(original, trial, 70)
    result = differential.analyze(original, trial, 70, 100, 50, 0, {}, revision)
    result['integrations'] = ticks
    if ticks['differences']:
        result['issues'].extend(ticks['differences'])
        result['status'] = 'review'
    return result


class WebDifferential(unittest.TestCase):
    def exercise(self, name, candidate):
        if not (os.getenv(name) and os.getenv(candidate)):
            self.skipTest(f'requires {name} and {candidate}')
        report = compare(Path(os.environ[name]).read_bytes(), Path(os.environ[candidate]).read_bytes())
        self.assertEqual(report['comparison']['pairs'], 700)
        self.assertTrue(report['candidate']['strict'] and report['stock']['strict'])
        self.assertLessEqual(set(report['issues']), {'stock missing or mistimed plant ticks'})
        self.assertTrue(all(pin['within'] for pin in report['pins'].values()))
        self.assertEqual(report['comparison']['trip_edges']['stock'],
                         report['comparison']['trip_edges']['candidate'])
        self.assertEqual(len(report['candidate']['replies']), 6)
        self.assertFalse([v for v in report['candidate']['diagnostics'] if v['kind'] == 'uart'])

    def test_v230(self):
        self.exercise('B2500_V230', 'B2500_WEB_V230')

    def test_v232(self):
        self.exercise('B2500_STOCK', 'B2500_WEB_V232')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--baseline', type=Path, help='save or reuse a stock trace')
    args = parser.parse_args()
    result = compare(args.stock.read_bytes(), args.candidate.read_bytes(), args.baseline)
    print(json.dumps(result, indent=2))
    raise SystemExit(result['status'] != 'pass')
