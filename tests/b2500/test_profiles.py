"""Fingerprint routing, native bindings and cross-profile reproducibility."""
from dataclasses import replace
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, catalog, discovery, profile
from devices.b2500.profile.targets import BASIC, LOCAL, PAGE_EXPORT, TARGETS
from tools import build_discovery

ROOT = Path(__file__).parents[2]
RECIPES = ROOT / 'recipes/b2500'
DATA = ROOT / 'verification/b2500/profiles'


PORTS = {
    'local': '26ba0d7adb23c8ec90312d83e94f895b6461eb4e07c27aef63a730cf7841ee25',
    'discovery': 'b7c1235784d69e0624256c03d5afa0a89ee0b14cd3a86ec4cf1bfda6cf936e8c',
    'controls': 'b34d8fb23339f162b0297bc53266b06e1171eaac9fd60107098bcd4bce3457c6',
    'adaptive-tuned': 'e830e5115335183cb0b9f5de8ae945dc918b935ce329856669fc4eb8f21181aa',
    'adaptive': '3129629101d108924d9c3736a03c38135a9a85fbe8a702d64e6ec4e672f4b0f1',
}


class Profiles(unittest.TestCase):
    def test_registry(self):
        self.assertEqual(PAGE_EXPORT, {profile.V230, profile.STOCK})
        for sha, target in TARGETS.items():
            entry = catalog.CATALOG[sha]
            self.assertEqual((entry['size'], entry['app']), (profile.SIZE, profile.APP))
            self.assertEqual(target.sha256, sha)
            self.assertTrue(catalog.PORTABLE <= build.supported_options(entry, target))
        for sha, entry in catalog.CATALOG.items():
            if sha not in TARGETS:
                expected = set() if entry['layout'] == 'migration' else catalog.PORTABLE
                self.assertEqual(build.supported_options(entry, None), expected)

    def test_native_binding(self):
        for target in (BASIC, replace(LOCAL, sha256=BASIC.sha256)):
            with self.assertRaises(ValueError):
                discovery.sections(live=True, target=target)
            with self.assertRaises(ValueError):
                build_discovery.generate(live=True, target=target)
        for options in ({}, dict(controls=True), dict(extended=True), dict(detail=True), dict(live=True)):
            self.assertIn('task', discovery.sections(**options))

    def test_command_address(self):
        self.assertEqual(profile._format_address(0x2fe00), bytes.fromhex('4ff60061 c0f60201 00bf'))
        for offset in (0, profile.APP-1, profile.SIZE):
            with self.assertRaises(ValueError):
                profile._format_address(offset)
        # Decode both immediates independently across alignment and bank boundaries.
        for offset in (profile.APP, 0xffff, 0x10000, 0x21234, 0x2ffff):
            raw = profile._format_address(offset)
            address = 0
            for i in (0, 4):
                lo, hi, imm8, reg = raw[i:i+4]
                self.assertEqual(reg & 15, 1)
                value = ((lo & 15) << 12) | ((hi & 4) << 9) | ((reg & 112) << 4) | imm8
                address |= value << (4*i)
            self.assertEqual(address, 0x08000000 + offset)

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'requires both stock images')
    def test_wrong_profile(self):
        for name, wrong in [('B2500_V230', LOCAL), ('B2500_STOCK', BASIC)]:
            image = Path(os.environ[name]).read_bytes()
            with self.assertRaises(ValueError):
                build.detailed(image, wrong, {'mqtt_host': 'lab.test'})
            info = build.inspect(image)
            self.assertTrue(info['native_mqtt'])
            self.assertIn('discovery.json', info['recipes'])
            self.assertIn('local.json', info['recipes'])
            self.assertEqual('live-control.json' in info['recipes'], name == 'B2500_STOCK')
            self.assertIn('lab.json', info['recipes'])
            with self.assertRaises(ValueError):
                build.inspect(image[:-1] + bytes([image[-1] ^ 1]))

    @unittest.skipUnless(os.getenv('B2500_ARCHIVE'), 'requires B2500 archive')
    def test_archive(self):
        # Pin the outputs of the pre-refactor builder, including manifest edits.
        baseline = build.read_json(DATA/'builds.json')
        options = {k: build.read_json(RECIPES/f'{k}.json') for k in baseline if k != 'all-shared'}
        options['all-shared'] = dict(options['lab'], fix_duplicate_h2=True)
        results = {name: {} for name in options}
        for sha, entry in catalog.CATALOG.items():
            image = (Path(os.environ['B2500_ARCHIVE'])/entry['files'][0]).read_bytes()
            self.assertEqual(build.digest(image), sha)
            info = build.inspect(image)
            for name, recipe in options.items():
                try:
                    candidate, manifest = build.build(image, recipe)
                except ValueError:
                    if name != 'all-shared':
                        self.assertNotIn(name+'.json', info['recipes'])
                    continue
                if name != 'all-shared':
                    self.assertIn(name+'.json', info['recipes'])
                if sha == BASIC.sha256 and name in PORTS:
                    # New ports are pinned separately from the original build matrix.
                    self.assertEqual(build.digest(candidate), PORTS[name])
                    continue
                results[name][sha] = [build.digest(candidate), build.digest(json.dumps(manifest, sort_keys=True).encode())]
        for name, records in results.items():
            with self.subTest(recipe=name):
                self.assertEqual(len(records), baseline[name]['images'])
                self.assertEqual(build.digest(json.dumps(records, sort_keys=True).encode()), baseline[name]['sha256'])

    def test_strict_communications(self):
        from devices.b2500.verify import strict_delta
        evidence = build.read_json(DATA/'communications.json')
        self.assertEqual(evidence['revision'], '3d018331450172459a3811da10e9a695edf0781b')
        self.assertEqual(evidence['recipe'], 'lab.json')
        expected = {BASIC.sha256: '6849194270550afc128caf496a8e881e671bd1a62eeaeaaae1e96fefcc731b58',
                    LOCAL.sha256: '098cc4c6705ed9742bff6ce6403bb9057628a91ab2f91c6eed2c6e298434d876'}
        for pair in evidence['pairs']:
            a, b = pair['stock'], pair['candidate']
            self.assertEqual(expected.pop(a['sha256']), b['sha256'])
            self.assertEqual(strict_delta(a, b), [])
            self.assertEqual(pair['additional_notes'], [])
            self.assertEqual((a['topic_root'], b['topic_root']), ('marstek_energy', 'plant'))
            self.assertIn('AT+QMTOPEN=0,"mqtt.test",8883', b['at'])
            for row in (a, b):
                self.assertTrue(row['strict'])
                self.assertEqual(row['seconds'], 45)
                self.assertEqual(row['replies'], ['runtime', 'cells', 'electrical'])
                self.assertTrue(all(v['note'] for v in row['violations']))
        self.assertFalse(expected)
