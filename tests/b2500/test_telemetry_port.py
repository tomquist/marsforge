"""Cross-check HMA-1 telemetry bindings and the sensor-only workshop."""
from io import BytesIO
from itertools import count
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlencode
from zipfile import ZipFile

from devices.b2500 import build, discovery, preflight, programmer, workshop
from devices.b2500.profile.targets import BASIC, LOCAL
from .test_profiles import DATA, PORTS, RECIPES


class TelemetryPort(unittest.TestCase):
    def test_sections(self):
        sections = discovery.sections(target=BASIC)
        reference = discovery.sections(target=LOCAL)
        self.assertEqual(set(sections), {'config', 'commands', 'table', 'task'})
        for name in ('config', 'commands', 'table'):
            self.assertEqual(sections[name], reference[name])
        self.assertNotEqual(sections['task'], reference['task'])
        for key in ('controls', 'extended', 'detail', 'live'):
            with self.assertRaises(ValueError):
                discovery.sections(target=BASIC, **{key: True})

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230.7')
    def test_workshop_and_export(self):
        image = Path(os.environ['B2500_V230']).read_bytes()
        html = workshop.page(image)
        self.assertNotIn(b'value=live-control', html)
        self.assertNotIn(b'name=grid_import_w', html)
        for name, sha in PORTS.items():
            self.assertIn(f'value={name}>'.encode(), html)
            options = build.read_json(RECIPES/f'{name}.json')
            fields = {k: options[k] for k in ('mqtt_host', 'mqtt_port', 'mqtt_publish_interval_s') if k in options}
            candidate, manifest = build.build(image, options)
            self.assertEqual(build.digest(candidate), sha)
            for extra in ('mqtt_controls', 'quiet_discovery', 'live_grid', 'reclaim_flash', 'balance_detail'):
                with self.assertRaises(ValueError):
                    build.build(image, dict(options, **{extra: True}))
            form = urlencode(dict(fields, preset=name))
            with ZipFile(BytesIO(workshop.bundle(image, form))) as bundle:
                self.assertEqual(bundle.read('patched.bin'), candidate)
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/name
                build.save(path, image, candidate, manifest)
                self.assertFalse(preflight.audit(path)['programmer_file_review_supported'])
                with self.assertRaisesRegex(ValueError, 'restricted to emulation'):
                    programmer.prepare(path, image.ljust(programmer.FLASH, b'\xff'))


def record(name):
    return build.read_json(DATA.parent/'compact-mqtt'/f'{name}.json')


class PortEvidence(unittest.TestCase):
    def test_strict_boot(self):
        from devices.b2500.verify import strict_delta
        for name, sha in PORTS.items():
            row = record(name)
            a, b = row['stock'], row['candidate']
            self.assertEqual((a['sha256'], b['sha256']), (BASIC.sha256, sha))
            self.assertTrue(a['strict'] and b['strict'])
            self.assertEqual(a['seconds'], b['seconds'])
            delta = strict_delta(a, b)
            self.assertEqual(row['additional_notes'], delta)
            # Preserve the known regression in the evidence. Never suppress
            # this difference in the verifier or treat it as stock behavior.
            self.assertEqual([(v['kind'], v['stock_count'], v['count']) for v in delta],
                             [('uart', 0, 3)] if name == 'discovery' else [])
            self.assertEqual(set(b['replies']), {'runtime', 'cells', 'electrical'})
            if name == 'discovery':
                self.assertEqual(b['discovery']['retained_configs'], 29)
                self.assertFalse(b['discovery']['polling'])

    def test_distinct_inputs(self):
        data = record('fixture')
        self.assertEqual(data['image'], PORTS['discovery'])
        self.assertTrue(data['strict'])
        self.assertEqual([v['count'] for v in data['violations'] if v['kind'] == 'uart'], [4])
        self.assertEqual(data['reported_masks'][:2], [264, 8193])
        self.assertEqual(data['balance_writes'], [])
        self.assertEqual(data['heatsink_c'], [20, 45])
        self.assertGreaterEqual(len(data['reported_adc']), 2)
        for sample in data['reported_adc']:
            self.assertEqual(sample, [3286, 2394])
        self.assertFalse(data['bad_crc'] or data['resets'])

    def test_reconnect(self):
        data = record('reconnect')
        self.assertTrue(data['strict'])
        self.assertEqual(data['image'], PORTS['discovery'])
        events = data['events']
        self.assertEqual([e['event'] for e in events if 'event' in e], ['sub', 'drop', 'sub'])
        again = max(e['seconds'] for e in events if e.get('event') == 'sub')
        topics = {e['topic'] for e in events if e['seconds'] > again and
                  e.get('topic', '').startswith('homeassistant/')}
        self.assertEqual(len(topics), 29)

    def test_retention_and_cadence(self):
        rows = record('broker')
        retained = {r['topic']: r['payload'] for r in rows if r['phase'] == 'late' and r['retain']}
        events = [(r['time'], r['topic'], r['payload'], r['topic'] in retained)
                  for r in rows if r['phase'] == 'live']
        ident = next(t.split('/')[1] for _, t, _, _ in events if t.startswith('mf/'))
        self.assertEqual(retained, {t: p for _, t, p, _ in events if t.startswith('homeassistant/')})
        frames, info = discovery.audit(events, ident, 10)
        self.assertEqual(info['retained_configs'], 29)
        self.assertEqual(frames['runtime'][1]['firmware'], 'V230.7')
        # One catch-up is valid. Two early intervals must not accumulate.
        changed = count(30, 9.7)
        drift = [(next(changed) if t == f'mf/{ident}/1' else sec, t, p, r) for sec, t, p, r in events]
        with self.assertRaisesRegex(ValueError, 'mistimed'):
            discovery.audit(drift, ident, 10)
        ha = record('ha')
        self.assertEqual(ha['devices'], [['B2500', 'Marstek']])
        self.assertEqual((len(ha['sensors']), ha['expired']), (29, 29))
