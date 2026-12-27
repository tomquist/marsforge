"""Check the exact control build and the command/readback contract."""
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, discovery, preflight

ROOT = Path(__file__).parents[2]
DATA = ROOT / 'verification/b2500/controls'
RECIPE = build.read_json(ROOT / 'recipes/b2500/controls.json')


class ControlsTests(unittest.TestCase):
    def test_sections(self):
        sections = discovery.sections(True)
        for key, limit in dict(render=226, settings=610, config=230, commands=104,
                               task=620, table=464).items():
            self.assertTrue(0 < len(sections[key]) <= limit)
        self.assertEqual(preflight.classify(RECIPE), 'emulator_only')

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232 stock')
    def test_build(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        image, _ = build.build(stock, RECIPE)
        self.assertEqual(len(image), len(stock))
        self.assertEqual(image[0x14952:0x149dc], stock[0x14952:0x149dc])
        branch = int.from_bytes(image[0x1486c:0x1486e], 'little')
        self.assertEqual(branch >> 11, 0b11100)
        self.assertEqual(0x14870 + (branch & 0x7ff)*2, 0x14c3e)
        self.assertEqual(image[0x14c3e:0x14c48], stock[0x14c3e:0x14c48])
        self.assertEqual(build.digest(image), build.read_json(DATA/'results.json')['candidate']['sha256'])
        for key, value in [('mqtt_controls', 1), ('mqtt_controls', False), ('mqtt_discovery', False),
                           ('local_json', False), ('mqtt_host', 'broker.example.org')]:
            with self.assertRaises(ValueError):
                build.build(stock, dict(RECIPE, **{key: value}))

    def test_retained_controls(self):
        rows = build.read_json(DATA/'broker.json')
        retained = {row['topic']: row['payload'] for row in rows if row['phase'] == 'late' and row['retain']}
        live = [(row['time'], row['topic'], row['payload'], row['topic'] in retained)
                for row in rows if row['phase'] == 'live']
        ident = next(t.split('/')[1] for _, t, _, _ in live if t.startswith('mf/'))
        self.assertEqual(retained, {t: p for _, t, p, _ in live if t.startswith('homeassistant/')})
        _, report = discovery.audit(live, ident, 10, True)
        self.assertEqual(report['retained_configs'], 35)
        with self.assertRaises(ValueError):
            discovery.audit(live, ident, 10)
        export = json.loads(retained[f'homeassistant/switch/{ident}/33/config'])
        for change in [dict(en=True), dict(ret=True), dict(opt=True), dict(stat_on='1'),
                       dict(cmd_t='test'), dict(pl_on='cd=31,touchuan_disa=1')]:
            with self.assertRaises(ValueError):
                discovery.check_control(dict(export, **change), ident, 33)

    def test_ha_and_mcu_round_trip(self):
        ha = build.read_json(DATA/'home-assistant.json')
        trial = build.read_json(DATA/'trial.json')
        self.assertEqual(len(ha['sensors']), 30)
        self.assertEqual(ha['synthetic_spread_mv'], 75)
        changed, restored = trial['rounds']
        self.assertEqual(ha['commands'], restored['commands'] + changed['commands'])
        self.assertEqual(restored['readback'][1], trial['initial'])
        self.assertEqual(changed['readback'][1],
                         dict(fktc=1, cs=1, md=1, tc_dis=0, do=80))
        self.assertEqual(trial['resets'], 1)
        self.assertIsNone(trial['fault'])
        self.assertEqual(trial['sha256'], build.read_json(DATA/'results.json')['candidate']['sha256'])
