"""Cross-check recorded V232.2 trials without requiring the stock binary."""
import os
from pathlib import Path
import unittest

from devices.b2500 import build, discovery, local_json, preflight, profile, composition, balance_forecast
from tools.grid_report import report
from devices.b2500.verify import strict_delta

ROOT = Path(__file__).parents[2]
DATA = ROOT / 'verification/b2500/v52'
OPTIONS = build.read_json(ROOT / 'recipes/b2500/cell-diagnostics.json')
SHA = '368a1933eb2dd4d139da085ac32eeca5b2ee33c446419e4bd145ba0bf8fb72cb'
REV = '3d018331450172459a3811da10e9a695edf0781b'


class Evidence(unittest.TestCase):
    def test_radio(self):
        before, after = [build.read_json(DATA/f'{name}.json') for name in ('no-retry', 'retry-result')]
        self.assertEqual(len(before['erases']), 33)
        self.assertEqual([r[1:] for r in before['erases']], [r[1:] for r in after['erases']])
        self.assertEqual([v['count'] for v in before['violations'] if v['kind'] == 'uart'], [3])
        self.assertEqual([v for v in after['violations'] if v['kind'] == 'uart'], [])
        self.assertEqual(strict_delta(before, after), [])
        options = build.read_json(ROOT / 'recipes/b2500/radio-retry.json')
        self.assertEqual(preflight.classify(options), 'emulator_only')
        for change in [dict(accounting_retry=1), dict(quiet_discovery=False)]:
            with self.assertRaises(ValueError):
                composition.layout(dict(options, **change))
        if os.getenv('B2500_STOCK'):
            stock = Path(os.environ['B2500_STOCK']).read_bytes()
            self.assertEqual(build.build(stock, options)[1]['sha256'], after['image'])
            del options['accounting_retry']
            self.assertEqual(build.build(stock, options)[1]['sha256'], before['image'])

    def test_boot(self):
        boot = build.read_json(DATA/'results.json')
        a, b = boot['stock'], boot['candidate']
        self.assertEqual((a['sha256'], b['sha256']), (profile.STOCK, SHA))
        self.assertTrue(a['strict'] and b['strict'])
        self.assertEqual(a['seconds'], b['seconds'])
        self.assertEqual(b['seconds'], discovery.observation_seconds(OPTIONS))
        self.assertEqual(b['discovery']['retained_configs'], discovery.entity_count(OPTIONS))
        self.assertEqual(strict_delta(a, b), [])
        self.assertEqual(boot['additional_notes'], [])
        self.assertEqual(preflight.classify(OPTIONS), 'emulator_only')
        self.assertEqual(sum(size for _, size in composition.layout(OPTIONS)[0].values()), 1460)

    def test_recovery(self):
        install, restore = build.read_json(DATA/'ota.json')
        cut, recover = build.read_json(DATA/'interrupted.json')
        self.assertEqual(install['target_file'], SHA)
        self.assertEqual(restore['input_sha256'], install['flash_sha256'])
        self.assertEqual(recover['input_sha256'], cut['flash_sha256'])
        self.assertEqual((cut['page_count'], cut['pending']), (9, 2))
        for leg in (install, restore, cut, recover):
            self.assertTrue(leg['strict'])
            self.assertEqual(leg['violations'], [])
        for leg in (install, restore, recover):
            self.assertEqual((leg['blocks_acknowledged'], leg['pages_read_back']), (1296, 81))
            self.assertTrue(leg['reset'] and leg['pending_cleared'] and leg['bootloader_and_header_preserved'])
        for leg in (restore, recover):
            self.assertEqual(leg['target_file'], profile.STOCK)
        self.assertEqual(recover['installed_app'], restore['installed_app'])

    def test_thermal(self):
        trial = build.read_json(DATA/'thermal.json')
        a, b = trial['stock'], trial['candidate']
        self.assertEqual((b['image'], b['revision']), (SHA, REV))
        self.assertEqual(balance_forecast.thermal_issues(a, b, 50, True), [])
        b['reports'][0]['fields'][6] = 0
        self.assertTrue(balance_forecast.thermal_issues(a, b, 50, True))

    def test_retained(self):
        rows = build.read_json(DATA/'broker.json')
        late = {r['topic']: r['payload'] for r in rows if r['phase'] == 'late' and r['retain']}
        live = [(r['time'], r['topic'], r['payload'], r['topic'] in late)
                for r in rows if r['phase'] == 'live']
        ident = next(t.split('/')[1] for _, t, _, _ in live if t.startswith('mf/'))
        self.assertEqual(late, {t: p for _, t, p, _ in live if t.startswith('homeassistant/')})
        frames, result = discovery.audit(live, ident, 10, controls=True, extended=True, detail=True)
        self.assertEqual(result['retained_configs'], 56)
        self.assertEqual(local_json.unpack(frames['runtime'][0])['h1'], OPTIONS['default_schedule_w'])
        self.assertEqual(frames['cells'][1]['balance_count'], 0)
        self.assertEqual(frames['cells'][1]['balance_thermal'], 0)

    def test_controls(self):
        ha = build.read_json(DATA/'home-assistant.json')
        mcu = build.read_json(DATA/'controls.json')
        self.assertEqual(mcu['sha256'], SHA)
        self.assertTrue(mcu['strict'])
        self.assertEqual((mcu['resets'], mcu['fault']), (1, None))
        self.assertEqual(ha['devices'], [['B2500', 'Marstek']])
        self.assertEqual((ha['expired'], len(ha['sensors'])), (51, 51))
        changed, original = mcu['rounds']
        self.assertEqual(ha['commands'], original['commands'] + changed['commands'])
        self.assertEqual(original['readback'][1], mcu['initial'])
        for key in ('fktc', 'cs', 'md', 'tc_dis', 'do'):
            self.assertNotEqual(changed['readback'][1][key], mcu['initial'][key])

    def test_matrices(self):
        for folder in (DATA.parent/'v51', DATA):
            result = report(folder/'stock', folder/'local', detail=folder == DATA)
            self.assertEqual(result, build.read_json(folder/'grid.json'))
            self.assertEqual((result['identities'], result['devices']), (6, 4))
            if folder == DATA:
                self.assertEqual((result['revision'], result['candidate']), (REV, SHA))
            for pair in result['pairs']:
                local = pair['candidate']
                self.assertGreaterEqual(pair['poll_delta'], -1)
                self.assertEqual(local['windows']['before_pairing']['export_samples'], 0)
                self.assertEqual(local['windows']['setup']['export_samples'], 0)
                self.assertLess(pair['export_delta_wh'], 0)
                self.assertLessEqual(local['settled_after_step_s'], pair['stock']['settled_after_step_s'])
                self.assertLessEqual(local['final_10s_max_error_w'], 5)
