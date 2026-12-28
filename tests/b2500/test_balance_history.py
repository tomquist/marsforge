"""Offline cell balance diagnostics, with an optional full MCU run."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock

from devices.b2500.balance_history import BalanceHistory
from devices.b2500.console import Console


def packet(mask=8, v=3620):
    cells = [3340] * 14
    cells[3] = v
    return json.dumps([13, *cells, *([0]*34), 0, 3, 0, 3500, mask, 1]).encode()


class ConsoleBalance(unittest.TestCase):
    def setUp(self):
        self.device = Mock(time=0)
        self.console = Console(self.device, None, 'marsforge/HMA-1/App/123/ctrl')

    def feed(self, t, payload, model=8):
        self.device.time = t
        self.device.plant.afe.balancing.return_value = model
        self.console.receive('mf/123/13', payload)

    def report(self):
        output = StringIO()
        with redirect_stdout(output):
            self.console.do_balance('')
        self.device.control.mqtt_inject.assert_not_called()
        return json.loads(output.getvalue())

    @unittest.skipUnless(os.getenv('B2500_BALANCE_IMAGE'), 'requires an uneven-pack simulation image')
    def test_strict_uneven(self):
        from datetime import datetime
        from marsemu import B2500, House, connect_house
        from marsemu.plant.battery import LfpPack
        from marsemu.fc41d.net import Network
        from devices.b2500.clock import body
        image = Path(os.environ['B2500_BALANCE_IMAGE']).read_bytes()
        pack = LfpPack(cells_n=14, capacity_ah=50, soc=.95)
        pack.cells[3].soc = 1
        net = Network()
        net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                          200, body(datetime(2026, 1, 1)))
        device = B2500(image, pack=pack, pv=[300, 300],
                       control_kwargs=dict(network=net, uid=bytes(range(12)), strict=True, strict_seed=5))
        self.addCleanup(device.close)
        house = House({'A': 400})
        connect_house(device, house)
        topics = []
        device.control.on('mqtt_subscribe', topics.append)
        device.run(40, until=lambda: bool(topics))
        self.assertTrue(topics)
        console = Console(device, house, topics[0])
        device.run(65 - device.time)
        cpu = device.control.machine
        result = console.balance.report(65)
        self.assertEqual(result['latest_model'], 8)
        self.assertTrue(cpu.strict)
        self.assertFalse(cpu.fault)
        self.assertEqual(cpu.reset_count, 1)
        self.assertFalse([v for v in cpu.violations() if not v['note']])
        self.assertGreaterEqual(result['model_comparisons'], 3)
        self.assertEqual(result['model_mismatches'], 0)
        self.assertEqual(result['current_estimate'], 8)
        self.assertGreater(result['cells'][3]['estimated_eligible_s'], 15)
        self.assertIn('persistent_spread', result['warnings'])

    def test_persistent_and_stale(self):
        self.assertEqual(self.report()['warnings'], ['no_cell_reports'])
        self.console.receive('mf/124/13', packet())
        for t in (2, 12, 21):
            self.feed(t, packet())
        report = self.report()
        self.assertEqual(report['warnings'], ['persistent_spread'])
        self.assertEqual(report['model_comparisons'], 3)
        self.assertEqual(report['cells'][3]['estimated_eligible_s'], 19)
        self.assertEqual(report['cells'][2]['estimated_eligible_s'], 0)
        self.device.time = 38
        self.assertEqual(self.report()['warnings'], ['stale'])
        self.assertIsNone(self.report()['current_estimate'])
        self.assertEqual(self.report()['window_s'], 19)

    def test_unknowns(self):
        self.feed(0, packet())
        self.feed(10, packet(0, 3500))
        self.feed(20, packet())
        self.feed(40, packet())
        self.feed(50, b'[13,0]')
        self.feed(60, packet())
        report = self.report()
        self.assertEqual(report['model_mismatches'], 1)
        self.assertEqual(report['cells'][3]['unknown_s'], 60)
        self.assertEqual(report['cells'][2]['unknown_s'], 40)
        self.assertEqual(report['warnings'], ['missing_forecast', 'model_mismatch', 'report_gap',
                                              'spread_alert', 'threshold_rounding'])

    def test_old_frames_and_mask_transitions(self):
        self.feed(0, packet())
        self.feed(10, packet(0), 0)
        self.feed(20, json.dumps(json.loads(packet())[:51]).encode())
        self.assertIsNone(self.report()['current_estimate'])
        self.assertEqual(self.report()['cells'][3]['unknown_s'], 20)
        self.assertEqual(self.report()['cells'][2]['unknown_s'], 10)
        self.assertEqual(self.report()['model_comparisons'], 2)

    def test_mismatch_and_threshold_uncertainty_are_per_cell(self):
        for v, model, warning in [(3500, 0, 'threshold_rounding'), (3520, 8, 'model_mismatch')]:
            self.console.balance = BalanceHistory()
            self.feed(0, packet(0, v), model)
            self.feed(10, packet(0, v), model)
            self.assertIn(warning, self.report()['warnings'])
            self.assertEqual(self.report()['cells'][3]['unknown_s'], 10)
            self.assertEqual(self.report()['cells'][4]['unknown_s'], 0)

    def test_changed_mode_or_threshold_and_incomplete_cells(self):
        self.feed(0, packet())
        row = json.loads(packet())
        row[52] = 3520
        self.feed(10, json.dumps(row).encode())
        row[51], row[49] = 1, 8
        self.feed(20, json.dumps(row).encode())
        row[1] = 0
        self.feed(30, json.dumps(row).encode())
        self.assertIsNone(self.report()['current_estimate'])
        self.assertTrue(all(c['unknown_s'] == 30 for c in self.report()['cells']))

    def test_thermal_interlock(self):
        self.feed(0, packet())
        self.assertIsNone(self.report()['estimated_thermal_block_s'])
        heated = json.dumps(json.loads(packet(0)) + [5, 3340, 3620, 0]).encode()
        for t in (10, 20, 40):
            self.feed(t, heated, 0)
        report = self.report()
        self.assertEqual(report['estimated_thermal_block_s'], 10)
        self.assertEqual(report['latest_thermal_flags'], 5)
        self.assertEqual(report['thermal_reports'], 3)
        self.assertIn('thermal_interlock', report['warnings'])
        self.feed(50, packet())
        self.assertNotIn('thermal_interlock', self.report()['warnings'])

    def test_ring_and_clock_restart(self):
        series = BalanceHistory(30)
        for t in range(150):
            series.record(30*t, {})
        self.assertEqual(series.report(30*149)['reports'], 144)
        self.assertEqual(series.report(30*149)['window_s'], 30*143)
        self.assertNotIn('report_gap', series.report(30*149)['warnings'])
        series.record(10, {})
        self.assertEqual(series.report(10)['reports'], 1)
        with self.assertRaises(ValueError):
            BalanceHistory(1)
