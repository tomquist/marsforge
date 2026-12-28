"""Regression tests for the factory schedule and MQTT quiet window."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from devices.b2500 import build, discovery, composition
from devices.b2500.profile.targets import BASIC, LOCAL

ROOT = Path(__file__).parents[2]
RECIPES = ROOT / 'recipes/b2500'
OPTIONS = build.read_json(RECIPES / 'cell-diagnostics.json')


class Startup(unittest.TestCase):
    def test_requirements(self):
        for key in ('quiet_discovery', 'balance_detail'):
            for bad in [0, False, None, 1, 'true']:
                with self.assertRaises(ValueError):
                    composition.layout(dict(OPTIONS, **{key: bad}))
        for value in [False, '80', 90.0, 0, 49, 256, 800]:
            with self.assertRaises(ValueError):
                composition.layout(dict(OPTIONS, default_schedule_w=value))
        for key in ('balance_alert_mv', 'mqtt_controls'):
            with self.assertRaises(ValueError):
                composition.layout({k: v for k, v in OPTIONS.items() if k != key})

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232')
    def test_build(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        for recipe, expected in [
            ('adaptive', 'a948c61d8cc1777a839ddff3fe9724a00f3f60b350ae457839a893d128073e28'),
            ('quiet-start', 'aa5579926319af95159eaa617fca8782d8f8907bcf8bb8e8c64ccf131037673a'),
            ('cell-diagnostics', '368a1933eb2dd4d139da085ac32eeca5b2ee33c446419e4bd145ba0bf8fb72cb'),
        ]:
            options = build.read_json(RECIPES / f'{recipe}.json')
            image, manifest = build.build(stock, options)
            self.assertEqual(len(image), len(stock))
            self.assertEqual(build.digest(image), expected)
            self.assertEqual(manifest['sha256'], expected)
        for value in (50, 100, 255):
            candidate = build.build(stock, dict(OPTIONS, default_schedule_w=value))[0]
            self.assertEqual(candidate[0x1645e:0x16462], bytes([79, 240, value, 1]))
            self.assertEqual(candidate[0x7800:0x1645e], image[0x7800:0x1645e])
            self.assertEqual(candidate[0x16462:], image[0x16462:])

    @unittest.skipUnless(shutil.which('arm-none-eabi-as'), 'requires ARM assembler')
    def test_source(self):
        with tempfile.TemporaryDirectory() as work:
            for name, blob in [('quiet', composition.QUIET), ('accounting', composition.RETRY)]:
                obj, raw = Path(work)/'quiet.o', Path(work)/'quiet.bin'
                subprocess.run(['arm-none-eabi-as', ROOT/f'devices/b2500/native/{name}.s',
                                '-o', obj], check=True)
                subprocess.run(['arm-none-eabi-objcopy', '-j', '.text', '-O', 'binary',
                                obj, raw], check=True)
                self.assertEqual(raw.read_bytes(), blob)

    def test_dispatch(self):
        try:
            import unicorn as uc
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest('requires Unicorn')
        vm = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        vm.mem_map(0x08000000, 0x30000)
        vm.mem_map(0x20007000, 0x1000)
        writes = []
        vm.hook_add(uc.UC_HOOK_MEM_WRITE, lambda *args: writes.append(args[2]))
        compact = BASIC.binding.telemetry
        original = LOCAL.binding.telemetry
        self.assertEqual(composition.quiet_dispatch(original), composition.QUIET)
        for layout, slot in [(original, discovery.entry(OPTIONS)),
                             (original, discovery.entry(dict(OPTIONS, balance_detail=False))),
                             (compact, compact.guard_slot)]:
            addr = 0x08000000 + slot
            vm.mem_write(addr, composition.quiet_dispatch(layout))
            for offset, pending in [(0, 4), (10, 3)]:
                for now in (100, 30000, 65535):
                    for age in (0, 849, 850, 999, 1000, 1049, 1050, 65535, None):
                        for state in (1, pending):
                            stamp = (now - age) % 65536 if age is not None else 0
                            vm.mem_write(0x20007872, now.to_bytes(2, 'little'))
                            vm.mem_write(layout.accounting, bytes(20))
                            vm.mem_write(layout.accounting + offset, bytes([state]) + bytes(7 if offset else 1) + stamp.to_bytes(2, 'little'))
                            quiet = state == pending or (stamp and 850 <= age < 1050)
                            target = 0x08000000 + (layout.mqtt_task if quiet else layout.upload_format + 8)
                            vm.reg_write(a.UC_ARM_REG_LR, 0x0800edbf)
                            vm.emu_start(addr | 1, target, count=40)
                            self.assertEqual(vm.reg_read(a.UC_ARM_REG_PC), target, (now, age, state, offset))
                            self.assertEqual(vm.reg_read(a.UC_ARM_REG_LR), 0x0800edbf)
        self.assertFalse(writes)

    def test_retry(self):
        try:
            import unicorn as uc
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest('requires Unicorn')
        vm = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        vm.mem_map(0x08000000, 0x30000)
        vm.mem_map(0x20007000, 0x1000)
        vm.mem_write(0x08000000 + composition.RETRY_BASE, composition.RETRY)
        vm.mem_write(0x08025ea8, b'\x70\x47')
        calls = []
        vm.hook_add(uc.UC_HOOK_CODE, lambda *args: calls.append(args[1]),
                    begin=0x08025ea8, end=0x08025ea8)
        for state, site in ((4, 0x1de96), (3, 0x1e02e)):
            addr = 0x08000000 + site
            from devices.b2500.balance import _call
            vm.mem_write(addr, _call(site, composition.RETRY_BASE) + b'\0\xbf')
            for age in (0, 398, 399, 400, 500, 501, 65535):
                for busy in (0, 1, 2):
                    for now in (100, 30000):
                        calls.clear()
                        vm.mem_write(0x20007872, now.to_bytes(2, 'little'))
                        vm.mem_write(0x20007c9c, bytes([busy, 0]) + ((now-age) % 65536).to_bytes(2, 'little'))
                        vm.reg_write(a.UC_ARM_REG_R0, state)
                        vm.reg_write(a.UC_ARM_REG_SP, 0x20008000)
                        vm.emu_start(addr | 1, addr + 6, count=40)
                        defer = busy == 1 and 399 <= age <= 500
                        self.assertEqual(vm.reg_read(a.UC_ARM_REG_PC), addr + 6)
                        self.assertEqual(vm.reg_read(a.UC_ARM_REG_SP), 0x20008000)
                        self.assertEqual(vm.reg_read(a.UC_ARM_REG_R0), state if defer else 0)
                        self.assertEqual(len(calls), int(not defer))
