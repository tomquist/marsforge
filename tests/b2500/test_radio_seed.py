"""Reproduce the alternate-ID check with python -m tests.b2500.test_radio_seed."""
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, differential, verify
from devices.b2500.profile.targets import BASIC
from .test_profiles import DATA, PORTS, RECIPES

SEED = 37
UID = bytes([0x25]) * 12


def capture():
    stock = Path(os.environ['B2500_V230']).read_bytes()
    options = build.read_json(RECIPES / 'discovery.json')
    candidate, _ = build.build(stock, options)
    settings = dict(strict=True, seconds=65, firmware='V230.7', uid=UID, strict_seed=SEED)
    before, _ = verify.boot(stock, {}, **settings)
    after, _ = verify.boot(candidate, options, **settings)
    return dict(seed=SEED, uid=UID.hex(), revision=differential.revision(),
                stock=before, candidate=after, additional_notes=verify.strict_delta(before, after))


class RadioSeed(unittest.TestCase):
    def test_strict_pair(self):
        row = build.read_json(DATA.parent / 'compact-mqtt/seed37.json')
        self.assertEqual((row['seed'], row['uid']), (SEED, UID.hex()))
        before, after = row['stock'], row['candidate']
        self.assertEqual((before['sha256'], after['sha256']), (BASIC.sha256, PORTS['discovery']))
        for trial in (before, after):
            self.assertTrue(trial['strict'])
            self.assertEqual(trial['seconds'], 65)
            self.assertTrue(all(v['note'] and v['kind'] != 'uart' for v in trial['violations']))
        self.assertEqual(verify.strict_delta(before, after), [])
        self.assertEqual(row['additional_notes'], [])
        self.assertLessEqual(abs(before['pv_w'] - after['pv_w']), 25)
        self.assertLessEqual(abs(before['soc'] - after['soc']), 1)
        self.assertEqual(after['discovery']['retained_configs'], 29)
        self.assertFalse(after['discovery']['polling'])


if __name__ == '__main__':
    print(json.dumps(capture(), indent=2))
