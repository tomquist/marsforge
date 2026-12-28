"""Cross-check archived HTTP payloads against the source page and fault runs."""
from hashlib import sha256
import json
from pathlib import Path
import unittest

from devices.b2500 import web
from devices.b2500.profile.targets import BASIC, LOCAL
from tests.fc41d.test_web import REQUESTS

RECORDS = Path(__file__).resolve().parents[2] / 'verification' / 'b2500' / 'web'


class Evidence(unittest.TestCase):
    def test_records(self):
        page = sha256((web.ROOT / 'web.html').read_bytes()).hexdigest()
        for version, target in [('230', BASIC), ('232', LOCAL)]:
            images, radios, revisions = set(), set(), set()
            for scenario in ('faults', '202409090159', '202512040635'):
                with self.subTest(version=version, scenario=scenario):
                    r = json.loads((RECORDS / f'{version}-{scenario}.json').read_text())
                    a, b = r['stock'], r['candidate']
                    self.assertEqual(a['image'], target.sha256)
                    self.assertTrue(a['strict'] and b['strict'])
                    self.assertFalse(any(z['kind'] == 'uart' or not z.get('note')
                                         for z in b['diagnostics']))
                    self.assertTrue(b['code_intact'])
                    self.assertFalse(b['fault'] or b['halted'] or b['resets'])
                    self.assertTrue(all(z['within'] for z in r['pins'].values()))
                    self.assertEqual(r['integrations']['pairs'], 10 * r['seconds'])
                    self.assertEqual(r['integrations']['differences'], {})
                    self.assertEqual(r['comparison']['pairs'], r['integrations']['pairs'])
                    self.assertEqual(r['status'], 'review' if r['issues'] else 'pass')
                    images.add(b['image'])
                    if scenario == 'faults':
                        revisions.add(r['marsemu'])
                        self.assertEqual(len(b['replies']), 6)
                        continue
                    revisions.update([a['marsemu'], b['marsemu']])
                    radios.add(b['radio'])
                    self.assertEqual(a['radio'], b['radio'])
                    self.assertEqual([x['start'] for x in b['requests'] if x['valid']], list(REQUESTS))
                    self.assertEqual(b['requests'][0]['body_sha256'], page)
                    self.assertEqual([x['status'] for x in b['requests']], [200, 200, 401, 200, 200, 200])
                    self.assertNotIn('meter cadence regression', r['issues'])
            self.assertEqual(len(images), 1)
            self.assertEqual(len(revisions), 1)
            self.assertEqual(len(radios), 2)
