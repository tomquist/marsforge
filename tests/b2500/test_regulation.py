"""Regulation parameter validation and execution of the linked Cortex-M hook."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from devices.b2500 import regulation as reg
from devices.b2500.profile.targets import LOCAL


class RegulationTests(unittest.TestCase):
    def test_validate(self):
        for key in reg.KEYS:
            for bad in (True, 1.5, '10', None, -1, 801):
                with self.assertRaises(ValueError):
                    reg.payload({key: bad})
        for bad in [dict(grid_import_w=101), dict(grid_deadband_w=16), dict(grid_ramp_w=49)]:
            with self.assertRaises(ValueError):
                reg.payload(bad)
        self.assertEqual(reg.payload({}), b'')
        self.assertEqual(reg.payload({k: 0 for k in reg.KEYS}), b'')
        with self.assertRaises(ValueError):
            list(reg.edits(b'', dict(grid_import_w=30)))
        self.assertEqual(len(reg.payload(dict(grid_import_w=100, grid_deadband_w=15, grid_ramp_w=800))), 84)

    @unittest.skipUnless(shutil.which('arm-none-eabi-as') and shutil.which('arm-none-eabi-objcopy'),
                         'requires the ARM embedded toolchain')
    def test_assembly(self):
        asm = Path(__file__).parents[2] / 'devices/b2500/native/regulation.s'
        with tempfile.TemporaryDirectory() as work:
            obj = Path(work) / 'regulation.o'
            raw = Path(work) / 'regulation.bin'
            subprocess.run(['arm-none-eabi-as', asm, '-o', obj], check=True)
            subprocess.run(['arm-none-eabi-objcopy', '-j', '.text', '-O', 'binary', obj, raw], check=True)
            self.assertEqual(raw.read_bytes(), reg.TEMPLATE)

    def test_native(self):
        try:
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
            from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R6, UC_ARM_REG_PC
        except ImportError:
            self.skipTest('requires Unicorn')
        vm = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        flash = 0x08000000
        config = 0x20008aa3
        vm.mem_map(flash, 0x30000)
        vm.mem_map(0x20008000, 0x1000)
        settings = dict(grid_import_w=30, grid_deadband_w=10, grid_ramp_w=200)
        hook, old, call = reg.hook(LOCAL)
        self.assertEqual(old, bytes.fromhex('90 f8 6c 00'))
        vm.mem_write(flash + hook, call)
        vm.mem_write(flash + reg.BASE, reg.payload(settings))

        def execute(watts, adaptive=1, mode=4, split=0, count=1):
            vm.mem_write(config + 12, bytes([mode, 0, 0, adaptive]))
            vm.mem_write(config + 108, bytes([split, count]))
            before = vm.mem_read(config, 128)
            vm.reg_write(UC_ARM_REG_R0, config)
            vm.reg_write(UC_ARM_REG_R6, watts & 0xffffffff)
            vm.emu_start(flash + hook + 1, flash + hook + 4, count=64)
            self.assertEqual(vm.reg_read(UC_ARM_REG_PC), flash + hook + 4)
            self.assertEqual(vm.reg_read(UC_ARM_REG_R0), split)
            self.assertEqual(vm.mem_read(config, 128), before)
            return int.from_bytes(vm.reg_read(UC_ARM_REG_R6).to_bytes(4, 'little'), 'little', signed=True)

        for watts, expected in [(-32768, -32768), (-8193, -8193), (-8192, -8222),
                                (-200, -230), (0, -30), (29, -1), (30, 0), (40, 0),
                                (41, 11), (229, 199), (230, 200), (450, 200), (8192, 200),
                                (8193, 8193), (32767, 32767)]:
            self.assertEqual(execute(watts), expected)
        for bypass in [dict(mode=5), dict(mode=12), dict(adaptive=0), dict(split=1), dict(count=2)]:
            self.assertEqual(execute(450, **bypass), 450)
        vm.mem_write(flash + reg.BASE, reg.payload(dict(grid_import_w=30)))
        self.assertEqual(execute(450), 420)
        self.assertEqual(execute(31), 1)

    def test_strict_trace(self):
        import json
        from tools.regulation_trial import validate
        path = Path(__file__).parents[2] / 'verification/b2500/regulation.json'
        report = json.loads(path.read_text())
        validate(report)
        self.assertEqual(report['settings']['grid_import_w'], 30)
        for key, value in [('fault', 'fault'), ('resets', 1), ('violations', [dict(note=False)]),
                           ('grid_w', [0] * 90), ('polls', [1] * 90)]:
            candidate = {**report['candidate'], key: value}
            with self.assertRaises(ValueError):
                validate(dict(report, candidate=candidate))
