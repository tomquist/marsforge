"""Cross-check HMA-1 telemetry bindings and the native workshop."""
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
        for key in ('detail', 'live'):
            with self.assertRaises(ValueError):
                discovery.sections(target=BASIC, **{key: True})

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230.7')
    def test_workshop_and_export(self):
        image = Path(os.environ['B2500_V230']).read_bytes()
        html = workshop.page(image)
        self.assertNotIn(b'name=use_live', html)
        self.assertIn(b'name=grid_import_w', html)
        for name, sha in PORTS.items():
            preset = 'adaptive' if name == 'adaptive-tuned' else name
            self.assertIn(f'name=use_{"grid" if preset == "adaptive" else preset}'.encode(), html)
            options = build.read_json(RECIPES/f'{name}.json')
            fields = {k: options[k] for k in ('mqtt_host', 'mqtt_port', 'mqtt_publish_interval_s',
                      'balance_alert_mv', 'grid_import_w', 'grid_deadband_w', 'grid_ramp_w') if k in options}
            candidate, manifest = build.build(image, options)
            self.assertEqual(build.digest(candidate), sha)
            for extra in ('quiet_discovery', 'live_grid', 'accounting_retry', 'balance_detail'):
                with self.assertRaises(ValueError):
                    build.build(image, dict(options, **{extra: True}))
            form = urlencode(dict(fields, preset=preset))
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


class OriginalTelemetryEvidence(unittest.TestCase):
    # The original captures demonstrate the pre-fix UART regression.
    ORIGINAL = '0bf2556c5b9af64a4128c1213f12ebcf2a77e5350e3d30dee9d2da977db5b124'

    def test_strict_boot(self):
        from devices.b2500.verify import strict_delta
        for name, sha in [('local', PORTS['local']), ('discovery', self.ORIGINAL)]:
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
        self.assertEqual(data['image'], self.ORIGINAL)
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
        data = record('reconnect-fixed')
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


class CompactRadioEvidence(unittest.TestCase):
    def test_radio_retry_preserves_erases(self):
        before, after = record('erase-before'), record('erase-after')
        self.assertEqual(before['image'], OriginalTelemetryEvidence.ORIGINAL)
        self.assertEqual(after['image'], PORTS['discovery'])
        for run, lost in [(before, 3), (after, 0)]:
            self.assertEqual(run['resets'], 0)
            self.assertTrue(all(v['note'] for v in run['violations']))
            self.assertEqual(sum(v['count'] for v in run['violations'] if v['kind'] == 'uart'), lost)
            self.assertEqual(len(run['erases']), 33)
        delays = []
        for (t1, *a), (t2, *b) in zip(before['erases'], after['erases']):
            self.assertEqual(a, b)
            if t1 != t2:
                delays.append(round(1000 * (t2 - t1)))
        self.assertEqual(delays, [40, 40])

    def test_sensor_fixture(self):
        data = record('fixture-fixed')
        self.assertEqual(data['image'], PORTS['discovery'])
        self.assertTrue(data['strict'])
        self.assertEqual(data['reported_masks'][:2], [264, 8193])
        self.assertFalse(data['balance_writes'] or data['bad_crc'] or data['resets'])
        self.assertGreaterEqual(len(data['reported_adc']), 2)
        for adc in data['reported_adc']:
            self.assertEqual(adc, [3286, 2394])
        self.assertTrue(all(v['note'] and v['kind'] != 'uart' for v in data['violations']))

    def test_strict_boot(self):
        from devices.b2500.verify import strict_delta
        for name, count in [('discovery', 29), ('controls', 35), ('adaptive', 52),
                            ('adaptive-tuned', 52)]:
            with self.subTest(recipe=name):
                row = record('discovery-fixed' if name == 'discovery' else name)
                stock, candidate = row['stock'], row['candidate']
                self.assertEqual((stock['sha256'], candidate['sha256']), (BASIC.sha256, PORTS[name]))
                self.assertTrue(stock['strict'] and candidate['strict'])
                self.assertEqual(stock['seconds'], candidate['seconds'])
                self.assertLessEqual(abs(stock['pv_w'] - candidate['pv_w']), 25)
                self.assertLessEqual(abs(stock['soc'] - candidate['soc']), 1)
                self.assertEqual(row['additional_notes'], strict_delta(stock, candidate))
                self.assertEqual(row['additional_notes'], [])
                self.assertEqual(candidate['discovery']['retained_configs'], count)
                self.assertFalse(candidate['discovery']['polling'])
                self.assertEqual(set(candidate['replies']), {'runtime', 'cells', 'electrical'})


class CompactControlEvidence(unittest.TestCase):
    def test_round_trip(self):
        stock = record('stock-writes')
        self.assertEqual(stock['sha256'], BASIC.sha256)
        self.assertEqual(stock['initial'], dict(fktc=0, cs=0, md=0, tc_dis=1, do=100))
        self.assertEqual(len(stock['rounds']), 2)
        self.assertEqual(stock['rounds'][0]['readback'][1], dict(fktc=1, cs=1, md=1, tc_dis=0, do=80))
        self.assertEqual(stock['rounds'][1]['readback'][1], stock['initial'])
        for name in ('controls', 'adaptive'):
            data = record(name + '-write')
            self.assertTrue(data['strict'] and stock['strict'])
            self.assertEqual(data['sha256'], PORTS[name])
            self.assertEqual(data['initial'], stock['initial'])
            self.assertEqual((data['fault'], data['resets']), (None, 1))
            self.assertEqual(len(data['rounds']), 2)
            for original, actual in zip(stock['rounds'], data['rounds']):
                self.assertEqual(original['commands'], actual['commands'])
                self.assertEqual(original['readback'][1], actual['readback'][1])
            retries = [r for step in data['rounds'] for r in step['retries']]
            self.assertEqual([r['command'] for r in retries], ['cd=18,md=0'] if name == 'controls' else [])
            for retry in retries:
                self.assertEqual(retry['before'][1], dict(stock['initial'], md=1))
            self.assertTrue(all(v['note'] and v['kind'] != 'uart' for v in data['violations']))

    def test_tuned_grid(self):
        from tools.regulation_trial import validate
        from devices.b2500.verify import strict_delta
        normal, legacy = record('tuned-numeric'), record('tuned-grid')
        self.assertTrue(normal['numeric_setup'])
        for run in (normal, legacy):
            self.assertEqual(run['stock'], record('regulation')['stock'])
            self.assertEqual(run['candidate']['image'], PORTS['adaptive-tuned'])
            self.assertEqual(run['settings'], dict(grid_import_w=30, grid_deadband_w=5, grid_ramp_w=150))
        validate(normal)
        self.assertEqual(normal['candidate']['polls'][-1], normal['stock']['polls'][-1])
        self.assertFalse(strict_delta(normal['stock'], normal['candidate']))
        # Preserve the incompatible setup client's missed plateau as a negative control.
        with self.assertRaisesRegex(ValueError, 'failed to settle at 78'):
            validate(legacy)
        self.assertEqual([(v['kind'], v['count']) for v in strict_delta(legacy['stock'], legacy['candidate'])],
                         [('uart', 2)])
