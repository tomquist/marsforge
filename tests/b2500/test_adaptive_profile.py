"""Reproduce the adaptive image, run negative checks and validate paired strict evidence."""
from io import BytesIO
import json
import os
from pathlib import Path
import unittest
from urllib.parse import urlencode
from zipfile import ZipFile

from devices.b2500 import build, discovery, local_json, preflight, profile, regulation, composition, workshop
from tools.strict_comparison import compare

ROOT = Path(__file__).parents[2]
DATA = ROOT / 'verification/b2500/v5'
RECIPE = build.read_json(ROOT / 'recipes/b2500/adaptive.json')
SHA = 'a948c61d8cc1777a839ddff3fe9724a00f3f60b350ae457839a893d128073e28'


class AdaptiveProfile(unittest.TestCase):
    def test_layout(self):
        sections, _, _ = composition.layout(RECIPE)
        self.assertEqual(preflight.classify(RECIPE), 'emulator_only')
        self.assertEqual(sections['balance'], ('0x2ec00', 512))
        self.assertEqual(sections['telemetry'], ('0x146bc', 338))
        self.assertEqual(sections['settings'], ('0x2f020', 6))
        self.assertEqual(sections['regulation'], ('0x2f030', 84))
        self.assertEqual(sum(size for addr, size in sections.values()), 1272)

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232 stock')
    def test_workshop(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        patched, _ = build.build(stock, RECIPE)
        self.assertEqual(build.digest(patched), SHA)
        self.assertEqual(stock[:0x7004], patched[:0x7004])
        self.assertEqual(stock[0x7008:profile.APP], patched[0x7008:profile.APP])
        self.assertEqual(len(patched), len(stock))
        self.assertIn(b'name=preset type=hidden value=adaptive', workshop.page(stock))
        fields = {k: RECIPE[k] for k in ('mqtt_host', 'mqtt_port', 'balance_alert_mv',
                  'mqtt_publish_interval_s', *regulation.KEYS)}
        with ZipFile(BytesIO(workshop.bundle(stock, urlencode(dict(fields, preset='adaptive'))))) as z:
            self.assertEqual(z.read('patched.bin'), patched)
            self.assertEqual(json.loads(z.read('recipe.json')), RECIPE)
        with self.assertRaises(ValueError):
            workshop.bundle(stock, urlencode(dict(fields, preset='adaptive', mqtt_topic_root='x')))
        for preset in ('quiet-start', 'cell-diagnostics'):
            options = build.read_json(ROOT / f'recipes/b2500/{preset}.json')
            form = urlencode(dict(fields, preset=preset, default_schedule_w=100))
            with ZipFile(BytesIO(workshop.bundle(stock, form))) as z:
                self.assertEqual(z.read('patched.bin'), build.build(stock, options)[0])
                self.assertEqual(json.loads(z.read('recipe.json')), options)
            with self.assertRaises(ValueError):
                workshop.bundle(stock, urlencode(dict(fields, preset=preset)))
        for option in [dict(balance_alert_mv=0), dict(mqtt_controls=False), dict(reclaim_flash=1),
                       dict(grid_import_w=101), dict(grid_ramp_w=1), dict(local_json=False),
                       dict(mqtt_host='x'*40 + '.test')]:
            with self.assertRaises(ValueError):
                build.build(stock, dict(RECIPE, **option))
        identity, _ = build.build(stock, dict(RECIPE, grid_import_w=0))
        site = regulation.SITE
        self.assertEqual(identity[site:site+4], stock[site:site+4])

    def test_ota(self):
        for name in ('ota', 'interrupted'):
            results = build.read_json(DATA/f'{name}.json')
            for result in results:
                self.assertTrue(result['strict'])
                self.assertEqual(result['violations'], [])
            self.assertEqual(results[-1]['target_file'], profile.STOCK)
            self.assertEqual(results[-1]['pages_read_back'], 81)
            self.assertTrue(results[-1]['pending_cleared'])
        self.assertEqual(build.read_json(DATA/'ota.json')[0]['target_file'], SHA)

    def test_comparison(self):
        for scenario in ('meter', 'uneven'):
            before = build.read_json(DATA/f'stock-{scenario}.json')
            after = build.read_json(DATA/f'v5-{scenario}.json')
            report = compare(before, after)
            self.assertEqual(report['candidate'], SHA)
            self.assertLess(report['max_pack_delta_v'], 1)
            if scenario == 'meter':
                self.assertLessEqual(abs(report['polls'][1] - report['polls'][0]), 1)
                for sample in after['samples'][-3:]:
                    self.assertLessEqual(abs(sample['grid_w'] - RECIPE['grid_import_w']), 5)
                with self.assertRaises(ValueError):
                    compare(before, dict(after, readback=[]))
            else:
                self.assertEqual(report['max_ac_delta_w'], 0)
                self.assertTrue(all(c['fields'][2:] == [0, 3500, 8, 1] for c in after['cells']))
            for change in (dict(strict=False), dict(seed=-1), dict(resets=1),
                           dict(violations=[dict(note=False)]), dict(balance_writes=[[0, 0, 0]])):
                with self.assertRaises(ValueError):
                    compare(before, dict(after, **change))

    def test_discovery(self):
        rows = build.read_json(DATA/'broker.json')
        retained = {r['topic']:r['payload'] for r in rows if r['phase'] == 'late' and r['retain']}
        live = [(r['time'], r['topic'], r['payload'], r['topic'] in retained)
                for r in rows if r['phase'] == 'live']
        ident = next(t.split('/')[1] for _, t, _, _ in live if t.startswith('mf/'))
        self.assertEqual(retained, {t:p for _, t, p, _ in live if t.startswith('homeassistant/')})
        reports, result = discovery.audit(live, ident, 10, True, True)
        self.assertEqual(result['retained_configs'], 52)
        # Reclaiming a delayed slot is allowed. Sustained early drift is not.
        shifted, i = [], 0
        for t, topic, payload, retained_flag in live:
            if topic == f'mf/{ident}/1':
                t = 30 + 9.7*i
                i += 1
            shifted.append((t, topic, payload, retained_flag))
        with self.assertRaisesRegex(ValueError, 'mistimed'):
            discovery.audit(shifted, ident, 10, True, True)
        raw = local_json.unpack(reports['runtime'][0])
        for key in (*regulation.KEYS, 'balance_alert_mv'):
            self.assertEqual(raw[key], RECIPE[key])
        self.assertEqual(raw['forge_version'], 5)
        self.assertEqual(reports['cells'][1]['balance_threshold_mv'], 3500)

    def test_commands(self):
        capture = build.read_json(DATA/'home-assistant.json')
        trial = build.read_json(DATA/'controls.json')
        self.assertEqual(len(capture['sensors']), 47)
        self.assertEqual(capture['synthetic_spread_mv'], 75)
        self.assertTrue(trial['strict'])
        self.assertEqual(trial['sha256'], SHA)
        changed, restored = trial['rounds']
        self.assertEqual(capture['commands'], restored['commands'] + changed['commands'])
        self.assertEqual(restored['readback'][1], trial['initial'])
        self.assertEqual(changed['readback'][1], dict(fktc=1, cs=1, md=1, tc_dis=0, do=80))

    def test_console(self):
        from unittest.mock import Mock
        from devices.b2500.console import Console
        device = Mock(time=0)
        console = Console(device, None, build.read_json(DATA/'controls.json')['topic'])
        for row in build.read_json(DATA/'broker.json'):
            if row['phase'] == 'live':
                device.time = row['time']
                console.receive(row['topic'], row['payload'].encode())
        self.assertEqual(console.telemetry['runtime']['values']['grid_import_w'], 30)
        self.assertEqual(console.history[-1]['estimated_mask'], 0)
        self.assertEqual(console.history[-1]['spread_mv'], 0)
        self.assertTrue(console.alerts)
        device.control.mqtt_inject.assert_not_called()

    def test_tuned_profile(self):
        opts = build.read_json(ROOT/'recipes/b2500/adaptive-tuned.json')
        result = build.read_json(DATA/'tuned-meter.json')
        self.assertEqual(regulation.parameters(opts), (30, 5, 150))
        self.assertEqual(result['comparison'], compare(build.read_json(DATA/'stock-meter.json'), result))
        if os.getenv('B2500_STOCK'):
            image, _ = build.build(Path(os.environ['B2500_STOCK']).read_bytes(), opts)
            self.assertEqual(build.digest(image), result['image'])

    def test_rediscovery(self):
        result = build.read_json(DATA/'reconnect.json')
        self.assertTrue(result['strict'])
        self.assertEqual(result['image'], SHA)
        events = result['events']
        self.assertEqual([r['event'] for r in events if 'event' in r], ['sub', 'drop', 'sub'])
        drop = next(r['seconds'] for r in events if r.get('event') == 'drop')
        self.assertEqual(len({r['topic'] for r in events
                              if r['seconds'] > drop and r.get('topic', '').endswith('/config')}), 52)

    def test_strict_notes_visible(self):
        from devices.b2500.verify import strict_delta
        result = build.read_json(DATA/'results.json')
        self.assertEqual(result['stock']['seconds'], result['candidate']['seconds'])
        self.assertEqual(strict_delta(result['stock'], result['candidate']), result['additional_notes'])
        self.assertEqual(len(result['additional_notes']), 1)
        note = result['additional_notes'][0]
        self.assertIn('USART1', note['text'])
        self.assertEqual((note['stock_count'], note['count']), (0, 3))
