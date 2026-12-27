"""Regression tests for the clock / CT002 handoff and paired simulation evidence."""
from pathlib import Path
import os
import unittest

from devices.b2500 import build, local_json
from tools import paired

ROOT = Path(__file__).resolve().parents[2]


class ClockGateTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232')
    def test_patch_scope(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        for name in ('local', 'discovery'):
            image, _ = build.build(stock, build.read_json(ROOT/f'recipes/b2500/{name}.json'))
            for pos, original, replacement in local_json.clock_start():
                self.assertEqual(stock[pos:pos+len(original)], original)
                self.assertEqual(image[pos:pos+len(replacement)], replacement)
            gate = local_json.GATE_OFFSET
            self.assertEqual(image[gate:gate+24], local_json.CLOCK_GATE)
            self.assertEqual(len(image), len(stock))
        other, _ = build.build(stock, {'private_clock': True})
        self.assertEqual(other[0x12AE4:0x12AEC], stock[0x12AE4:0x12AEC])

    def test_shared_at_transaction(self):
        try:
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
            from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_PC, UC_ARM_REG_LR
        except ImportError:
            self.skipTest('requires Unicorn')
        cpu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        base = 0x08000000
        cpu.mem_map(base, 0x30000)
        cpu.mem_map(0x20007000, 0x1000)
        cpu.mem_write(base + local_json.GATE_OFFSET, local_json.CLOCK_GATE)
        for pos, _, data in local_json.clock_start():
            cpu.mem_write(base + pos, data)
        for timer, length in [(0, 0), (1, 0), (0, 90), (65535, 108)]:
            cpu.mem_write(0x20007DBC, timer.to_bytes(2, 'little'))
            cpu.mem_write(0x20007DC6, length.to_bytes(2, 'little'))
            cpu.reg_write(UC_ARM_REG_R0, 0x20007D62)
            cpu.emu_start(base + 0x12AE5, base + 0x12AE6, count=1)
            end = base + (0x12AEC if timer or length else 0x24384)
            cpu.emu_start(base + 0x12AE9, end, count=12)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_PC), end)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_LR), base + 0x12AED)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R1), 3)
            self.assertEqual(cpu.reg_read(UC_ARM_REG_R0), 0 if timer or length else 0x20007D62)
            self.assertEqual(int.from_bytes(cpu.mem_read(0x20007DBC, 2), 'little'), timer)
            self.assertEqual(int.from_bytes(cpu.mem_read(0x20007DC6, 2), 'little'), length)


class PairTests(unittest.TestCase):
    def test_hardware(self):
        specs = [paired.hardware(i) for i in range(24)]
        self.assertEqual(len({s['uid'] for s in specs}), 24)
        self.assertEqual([s['uid'] for s in specs[:3]], paired.ORIGINAL)
        for key in ('wifi_mac', 'ble_mac'):
            self.assertEqual(len({s['radio'][key] for s in specs[3:]}), 21)

    def test_published_comparison(self):
        data = ROOT / 'verification/b2500'
        report = build.read_json(data/'paired.json')
        images = {k: v['image'] for k, v in build.read_json(data/'protection.json')['runs'].items()}
        rows = report['runs']
        self.assertEqual(report, paired.compare(rows, images, report['marsemu'], 24))
        self.assertFalse(report['issues'])
        self.assertEqual(len({r['topic'].split('/')[3] for r in rows}), 22)
        for name, folder in [('local', 'local-json'), ('discovery', 'discovery')]:
            self.assertEqual(images[name], build.read_json(data/folder/'results.json')['candidate']['sha256'])
            install, restore = build.read_json(data/folder/'ota.json')
            self.assertEqual(install['target_file'], images[name])
            self.assertEqual(restore['target_file'], images['stock'])
        with self.assertRaises(ValueError):
            paired.compare(rows[:-1], images, report['marsemu'], 24)
        with self.assertRaises(ValueError):
            paired.compare(rows + rows[:1], images, report['marsemu'], 24)
        altered = [dict(rows[0], uid='00' * 12), *rows[1:]]
        with self.assertRaises(ValueError):
            paired.compare(altered, images, report['marsemu'], 24)
        # Re-evaluate the evidence even if the cached verdict says success.
        bad = dict(rows[0]['samples'][0], grid_w=200, ac_w=0)
        altered[0] = dict(rows[0], samples=[bad, *rows[0]['samples'][1:]])
        self.assertTrue(paired.compare(altered, images, report['marsemu'], 24)['issues'])
        gate = dict(rows[0]['protection'], peak_forbidden_a={'charge': 0.001, 'discharge': 0})
        altered[0] = dict(rows[0], protection=gate)
        self.assertTrue(paired.compare(altered, images, report['marsemu'], 24)['issues'])
