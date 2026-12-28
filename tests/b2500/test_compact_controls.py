"""Cross-check compact control images and execute their native MQTT formatter."""
import os
from pathlib import Path
import unittest

from devices.b2500 import build, discovery, preflight
from devices.b2500.profile.targets import BASIC

ROOT = Path(__file__).parents[2]


class CompactControls(unittest.TestCase):
    def test_capacity(self):
        for extended in (False, True):
            code = discovery.sections(True, extended, target=BASIC)
            for name, capacity in dict(render=226, settings=610, config=230,
                                       commands=104, task=620, table=512).items():
                self.assertTrue(0 < len(code[name]) <= capacity, name)
            self.assertIn(b'Cell spread\0', code['table'])
            self.assertIn(b'cd=31,touchuan_disa=0', code['settings'])

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230 stock')
    def test_placement(self):
        stock = Path(os.environ['B2500_V230']).read_bytes()
        for recipe in ('controls', 'adaptive'):
            options = build.read_json(ROOT/f'recipes/b2500/{recipe}.json')
            image, _ = build.build(stock, options)
            self.assertEqual(preflight.classify(options), 'emulator_only')
            self.assertEqual(len(image), len(stock))
            # The branch skips the retired stores, preserving the literal
            # pool and the final argument setup and formatting call.
            branch = int.from_bytes(image[0x14620:0x14622], 'little')
            self.assertEqual(branch >> 11, 0b11100)
            self.assertEqual(0x14624 + (branch & 0x7ff)*2, 0x149f2)
            self.assertEqual(image[0x14706:0x14790], stock[0x14706:0x14790])
            self.assertEqual(image[0x149f2:0x149fc], stock[0x149f2:0x149fc])
            table = discovery.sections(True, recipe == 'adaptive', target=BASIC)['table']
            self.assertEqual(image[0x2fc00:0x2fc00+len(table)], table)

    def _cpu(self, image, ident):
        try:
            import unicorn as uc
        except ImportError:
            self.skipTest('requires Unicorn')
        cpu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        cpu.mem_map(0x08000000, len(image))
        cpu.mem_map(0x20000000, 0x20000)
        cpu.mem_write(0x08000000, image)
        # Stub the stock MQTT poll and stop at radio transmission.
        # Leave stock strlen and sprintf intact.
        cpu.mem_write(0x0801aa58, b'\x70\x47')
        cpu.mem_write(0x2000d81a, ident + b'\0')
        cpu.mem_write(0x2000dd29, ident + b'/')
        for offset, value in ((0x7c82, 1), (0x7c84, 4), (0x7d21, 3), (0x7d28, 2)):
            cpu.mem_write(0x20000000 + offset, bytes([value]))
        cpu.mem_write(0x20007872, (2000).to_bytes(2, 'little'))
        return cpu

    def _send(self, cpu, slot):
        from unicorn import arm_const as arm
        cpu.mem_write(0x2000e398, (1375).to_bytes(2, 'little') + bytes([slot]))
        cpu.reg_write(arm.UC_ARM_REG_SP, 0x2001f000)
        cpu.emu_start(0x0802f695, 0x08024860, count=200000)
        self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_PC), 0x08024860)
        self.assertEqual(cpu.reg_read(arm.UC_ARM_REG_R0), 0x2000e3a1)
        return bytes(cpu.mem_read(0x2000e3a1, 1024)).split(b'\0')[0]

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230 stock')
    def test_native_settings(self):
        stock = Path(os.environ['B2500_V230']).read_bytes()
        options = build.read_json(ROOT/'recipes/b2500/adaptive.json')
        ident = b'a' * 32
        for target, deadband, ramp, alert in [(0, 0, 0, 1), (65, 4, 250, 70), (100, 15, 800, 500)]:
            options.update(grid_import_w=target, grid_deadband_w=deadband,
                           grid_ramp_w=ramp, balance_alert_mv=alert)
            image, _ = build.build(stock, options)
            cpu = self._cpu(image, ident)
            # Preload a short runtime frame and bypass the stock ADC reads.
            cpu.mem_write(0x0801b604, b'\x70\x47')
            cpu.mem_write(0x2000dfa1, b'[1,2]\0')
            payload = b'[1,2,5,%d,%d,%d,%d]' % (target, deadband, ramp, alert)
            self.assertEqual(self._send(cpu, 16),
                             b'AT+QMTPUB=0,0,0,0,"mf/%s/1",%d,"%s"\r\n' % (ident, len(payload), payload))

    @unittest.skipUnless(os.getenv('B2500_V230'), 'requires V230 stock')
    def test_retained_announcements(self):
        stock = Path(os.environ['B2500_V230']).read_bytes()
        for recipe, capture in (('controls', 'controls'), ('adaptive', 'v5')):
            options = build.read_json(ROOT/f'recipes/b2500/{recipe}.json')
            image, _ = build.build(stock, options)
            rows = build.read_json(ROOT/f'verification/b2500/{capture}/broker.json')
            configs = {r['topic']: r for r in rows if r['phase'] == 'late' and r['retain']}
            self.assertEqual(len(configs), discovery.entity_count(options))
            ident = next(iter(configs)).split('/')[2].encode()
            cpu = self._cpu(image, ident)
            for row in configs.values():
                key = int(row['topic'].split('/')[3])
                slot = (key//13)*16 + key%13 + 3
                actual = self._send(cpu, slot)
                payload = row['payload'].encode()
                expected = b'AT+QMTPUB=0,0,0,1,"%s",%d,"%s"\r\n' % (
                    row['topic'].encode(), len(payload), payload)
                self.assertEqual(actual, expected)
