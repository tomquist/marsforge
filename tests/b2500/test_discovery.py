"""Cross-check captured MCU packets, local allocation and broker retention."""
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, discovery, local_json, preflight, space

ROOT = Path(__file__).parents[2]
DATA = ROOT / 'verification/b2500/discovery'
RECIPE = build.read_json(ROOT / 'recipes/b2500/discovery.json')
ROWS = json.loads((DATA / 'broker.json').read_text())
ID = ROWS[0]['topic'].split('/')[1]


def captured():
    # Brokers normally clear RETAIN on live delivery. Restore the original
    # intent only for topics also seen retained by the late subscriber.
    retained = {row['topic'] for row in ROWS if row['phase'] == 'late' and row['retain']}
    return [(row['time'], row['topic'], row['payload'], row['topic'] in retained)
            for row in ROWS if row['phase'] == 'live']


class DiscoveryTests(unittest.TestCase):
    def test_retained(self):
        live = {t: p for _, t, p, _ in captured() if t.startswith('homeassistant/')}
        late = [r for r in ROWS if r['phase'] == 'late']
        self.assertTrue(all(r['retain'] and live.get(r['topic']) == r['payload'] for r in late))
        self.assertEqual(set(live), {r['topic'] for r in late})
        reports, result = discovery.audit(captured(), ID, 10)
        self.assertEqual(result['retained_configs'], 29)
        self.assertEqual(reports['runtime'][1]['pe'], 50)
        self.assertEqual(reports['cells'][1]['a0'], 3308)
        self.assertEqual(reports['electrical'][1]['ntc1'], 3129)
        self.assertEqual(set(reports), {'runtime', 'cells', 'electrical'})

    def test_fail_closed(self):
        events = captured()
        for bad in (events[:3] + events[4:], events[:16] + events[17:],
                    [(t, k, v, False) for t, k, v, _ in events]):
            with self.assertRaises(ValueError):
                discovery.audit(bad, ID, 10)
        with self.assertRaises(ValueError):
            discovery.audit(events, '0' * 32, 10)

    def test_sensor_mapping(self):
        rows = [json.loads(p) for _, t, p, _ in captured() if t.startswith('homeassistant/')]
        frames = {int(t.split('/')[-1]): local_json.unpack(p)
                  for _, t, p, _ in captured() if t.startswith('mf/')}
        expected = {
            'Charge': (1, 'pe', '%'), 'Capacity': (1, 'kn', 'Wh'),
            'Solar 1': (1, 'w1', 'W'), 'Solar 2': (1, 'w2', 'W'),
            'Output 1': (1, 'g1', 'W'), 'Output 2': (1, 'g2', 'W'),
            'Coolest': (1, 'tl', '°C'), 'Warmest': (1, 'th', '°C'),
            'WiFi': (1, 'ws', 'dBm'), 'Pack voltage': (16, 'bv', 'mV'),
            'Pack current': (16, 'bc', 'mA'), 'Balance mask': (13, 'bal', ''),
            'Monitor flags': (13, 'bstat', ''), 'Heatsink 1': (16, 'ntc1', 'ADC'),
            'Heatsink 2': (16, 'ntc2', 'ADC'),
            **{f'Cell {i+1}': (13, f'a{i:x}', 'mV') for i in range(14)},
        }
        self.assertEqual({row['name'] for row in rows}, set(expected))
        ha = build.read_json(DATA/'home-assistant.json')
        self.assertEqual(ha['expired'], 29)
        for row in rows:
            name = row['name']
            frame, key, unit = expected[name]
            index = list(frames[frame]).index(key) + 1
            self.assertEqual(row['stat_t'], f'mf/{ID}/{frame}')
            self.assertEqual(row['val_tpl'], "{{value_json[" + str(index) + "]|default('unknown')}}")
            self.assertEqual(row['unit_of_meas'], unit)
            self.assertEqual(ha['sensors']['B2500 ' + name], [str(frames[frame][key]), unit])

    def test_linked_regions(self):
        for name, size in [('task', 620), ('table', 448), ('config', 230), ('commands', 128)]:
            data = discovery.sections()[name]
            self.assertTrue(0 < len(data) <= size)
        self.assertEqual(preflight.classify(RECIPE), 'emulator_only')

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232 stock')
    def test_rebuild(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        image, manifest = build.build(stock, RECIPE)
        measured = space.measure(stock, image, manifest)
        self.assertEqual(measured, build.read_json(DATA/'space.json')['reports'][0])
        self.assertEqual(image[:0x7004], stock[:0x7004])
        self.assertEqual(image[0x7008:0xEDBA], stock[0x7008:0xEDBA])
        self.assertEqual(image[0x2F938:0x2F940], b'local=1\0')
        self.assertEqual(int.from_bytes(image[0x2F7A8:0x2F7AA], 'little'), 625)
        slower, _ = build.build(stock, dict(RECIPE, mqtt_publish_interval_s=30))
        self.assertEqual(int.from_bytes(slower[0x2F7A8:0x2F7AA], 'little'), 1875)
        for key, value in [('mqtt_discovery', 1), ('mqtt_topic_root', 'test'),
                           ('mqtt_host', 'broker.example.org'), ('http_domain', 'vendor.test'),
                           ('mqtt_publish_interval_s', True), ('mqtt_publish_interval_s', 9),
                           ('mqtt_publish_interval_s', 31), ('balance_status', 1)]:
            with self.assertRaises(ValueError):
                build.build(stock, dict(RECIPE, **{key: value}))
