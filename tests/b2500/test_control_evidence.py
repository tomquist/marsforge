"""Audit the local grid profile's emulator records without vendor firmware."""
import os
from pathlib import Path
import unittest

from devices.b2500 import balance_forecast, build, discovery, profile
from devices.b2500.verify import strict_delta
from tools import grid_report, live_trial, protection_trial
from tools.paired import hardware

ROOT = Path(__file__).parents[2]
DATA = ROOT / 'verification/b2500/live-control'
SHA = 'c5e3933e51084d50ff7d649ba26173d75044fde86575656ad65fec6e27e584d9'
REV = '3d018331450172459a3811da10e9a695edf0781b'


def record(name):
    return build.read_json(DATA / f'{name}.json')


class ControlEvidence(unittest.TestCase):
    def test_build(self):
        options = build.read_json(ROOT / 'recipes/b2500/live-control.json')
        if os.getenv('B2500_STOCK'):
            stock = Path(os.environ['B2500_STOCK']).read_bytes()
            self.assertEqual(build.build(stock, options)[1]['sha256'], SHA)
        report = record('space')['reports'][0]
        self.assertEqual(report['at_end'], 19)
        space = report['reclaimed']
        self.assertEqual((space['capacity'], space['allocated'], space['free']), (2594, 2073, 521))
        self.assertEqual(sum(v['size'] for v in space['objects'].values()), space['allocated'])

    def test_live(self):
        row = record('live')
        self.assertEqual((row['image'], row['revision']), (SHA, REV))
        live_trial.validate(row)
        row['commands'][6][2] = '00000000'
        with self.assertRaises(ValueError):
            live_trial.validate(row)

    def test_discovery(self):
        rows = record('broker')
        late = {r['topic']: r['payload'] for r in rows if r['phase'] == 'late' and r['retain']}
        live = [(r['time'], r['topic'], r['payload'], r['topic'] in late)
                for r in rows if r['phase'] == 'live']
        ident = next(t.split('/')[1] for _, t, _, _ in live if t.startswith('mf/'))
        self.assertEqual(late, {t: p for _, t, p, _ in live if t.startswith('homeassistant/')})
        _, info = discovery.audit(live, ident, 10, controls=True, extended=True, detail=True, live=True)
        self.assertEqual(info['retained_configs'], 58)
        ha = record('ha')
        self.assertEqual((len(ha['sensors']), ha['expired']), (51, 51))
        self.assertEqual(ha['devices'], [['B2500', 'Marstek']])

    def test_reconnect(self):
        data = record('reconnect')
        self.assertEqual((data['image'], data['strict'], data['resets'], data['fault']), (SHA, True, 0, None))
        events = data['events']
        self.assertEqual([e['event'] for e in events if 'event' in e], ['sub', 'drop', 'sub'])
        before, drop, after = [e['seconds'] for e in events if 'event' in e]
        configs = [e for e in events if e.get('topic', '').startswith('homeassistant/')]
        self.assertTrue(0 < sum(before < e['seconds'] < drop for e in configs) < 58)
        self.assertEqual(len({e['topic'] for e in configs if e['seconds'] > after}), 58)

    def test_roundtrip(self):
        mcu = record('controls')
        self.assertEqual((mcu['sha256'], mcu['strict'], mcu['fault'], mcu['resets']), (SHA, True, None, 1))
        changed, original = mcu['rounds']
        # HA exercises the five stock switches/numbers in the opposite order
        # and the grid settings in the same order as the MCU trial.
        first, second = changed['commands'], original['commands']
        self.assertEqual(record('ha')['commands'], second[:5] + first[5:] + first[:5] + second[5:])
        self.assertEqual([r['command'] for r in changed['retries']], ['cd=90,i=65'])
        self.assertEqual(changed['retries'][0]['before'][1]['grid_import_w'], 30)
        self.assertEqual(changed['readback'][1]['grid_import_w'], 65)
        self.assertEqual(original['retries'], [])
        self.assertFalse(any(90 <= t < 91 for t in mcu['dispatch']))
        self.assertIn(107, mcu['dispatch'])
        self.assertEqual(mcu['words'][5], [91, 'cd=90,i=65', '00000000'])
        self.assertTrue(all(v['note'] for v in mcu['violations']))
        self.assertEqual(original['readback'][1], mcu['initial'])
        self.assertEqual(len(mcu['initial']), 7)
        for key, value in mcu['initial'].items():
            self.assertNotEqual(changed['readback'][1][key], value)

    def test_startup(self):
        data = record('startup')
        self.assertEqual((data['stock'], data['candidate'], data['revision']), (profile.STOCK, SHA, REV))
        self.assertTrue(data['strict'] and data['guard'])
        self.assertEqual((data['seconds'], len(data['runs'])), (.3, 100))
        for i, row in enumerate(data['runs']):
            self.assertEqual(row['seed'], 4200 + i)
            for key, value in hardware(i+6).items():
                self.assertEqual(row[key], value)
            outcome = data['outcomes'][row['outcome']]
            self.assertEqual(outcome['entry'], [1])
            self.assertTrue(all(v['note'] for v in outcome['notes']))

    def test_boot(self):
        data = record('result')
        a, b = data['stock'], data['candidate']
        self.assertEqual((a['sha256'], b['sha256']), (profile.STOCK, SHA))
        self.assertTrue(a['strict'] and b['strict'])
        self.assertEqual(a['seconds'], b['seconds'])
        self.assertEqual(b['discovery']['retained_configs'], 58)
        self.assertEqual(strict_delta(a, b), [])
        self.assertEqual(data['additional_notes'], [])

    def test_grid(self):
        data = grid_report.report(DATA.parent/'v52'/'stock', DATA/'grid', live=True)
        self.assertEqual(data, record('comparison'))
        self.assertEqual((data['stock'], data['candidate'], data['revision']), (profile.STOCK, SHA, REV))
        self.assertEqual(data['summary']['candidate']['unsettled'], 0)
        reference = DATA.parent/'v52'
        self.assertEqual(data['summary'], build.read_json(reference/'grid.json')['summary'])
        deviations = []
        for pair in data['pairs']:
            name = f"{pair['index']}.json"
            old, new = (build.read_json(folder/name) for folder in (reference/'local', DATA/'grid'))
            for field in ('uid', 'seed', 'revision', 'radio'):
                self.assertEqual(old[field], new[field])
            self.assertEqual(old['samples'][-1]['polls'], new['samples'][-1]['polls'])
            deviations.extend((round(abs(x-y), 1), i) for i, (x, y) in
                              enumerate(zip(old['grid_w'], new['grid_w'], strict=True), 1))
        self.assertEqual(max(deviations), (27.6, 51))

    def test_protection(self):
        data = record('protection')
        self.assertEqual((data['revision'], data['candidate']['image']), (REV, SHA))
        self.assertEqual(len(data['levels']), 32)
        protection_trial.validate(data['stock'], data['candidate'])
        thermal = record('thermal')
        a, b = thermal['stock'], thermal['candidate']
        self.assertEqual((a['image'], b['image'], b['revision']), (profile.STOCK, SHA, REV))
        self.assertEqual(balance_forecast.thermal_issues(a, b, 50, True), [])
        self.assertEqual(thermal['issues'], [])

    def test_recovery(self):
        data = record('ota')
        self.assertEqual((data['stock'], data['candidate'], data['revision']), (profile.STOCK, SHA, REV))
        cold, full = data['cold'], data['full_recoveries']
        self.assertEqual((len(cold), data['boundaries']), (36, 82))
        self.assertEqual(set(full), {'install', 'restore'})
        self.assertEqual(len(set(full.values())), 2)
        install, restore = (data['transfers'][d] for d in ('install', 'restore'))
        self.assertEqual(restore['input_sha256'], install['flash_sha256'])
        self.assertEqual(install['target_file'], SHA)
        for direction, key in full.items():
            self.assertEqual(sorted(p for row in cold.values() for p in row[direction]), list(range(82)))
            self.assertTrue(cold[key][direction])
            self.assertEqual(cold[key]['result']['input_sha256'], key)
        for key, row in cold.items():
            result = row['result']
            self.assertTrue(result['strict'])
            self.assertEqual(result['violations'], [])
            if key not in full.values():
                self.assertTrue(result['handshake'])
        for leg in [install, restore, *(cold[k]['result'] for k in full.values())]:
            self.assertTrue(leg['strict'] and leg['pending_cleared'] and leg['reset'])
            self.assertTrue(leg['bootloader_and_header_preserved'])
            self.assertEqual(leg['violations'], [])
            self.assertEqual((leg['blocks_acknowledged'], leg['pages_read_back']), (1296, 81))
            if leg is not install:
                self.assertEqual(leg['target_file'], profile.STOCK)
                self.assertEqual(leg['installed_app'], restore['installed_app'])
