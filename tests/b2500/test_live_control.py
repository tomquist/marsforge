"""Execute the linked MQTT policy and regulation hooks on a Cortex-M model."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from io import BytesIO
from urllib.parse import urlencode
from zipfile import ZipFile

from devices.b2500 import build, composition, discovery, preflight, reclaim, regulation, workshop

ROOT = Path(__file__).parents[2]
OPTIONS = build.read_json(ROOT/'recipes/b2500/live-control.json')
SESSION = 0x2000e3a8
FLASH = 0x08000000


class Profile(unittest.TestCase):
    def test_requirements(self):
        for bad in (False, None, 1, 'true'):
            with self.assertRaises(ValueError):
                composition.layout(dict(OPTIONS, live_grid=bad))
        for key in ('balance_detail', 'balance_alert_mv', 'mqtt_controls'):
            with self.assertRaises(ValueError):
                composition.layout({k: v for k, v in OPTIONS.items() if k != key})
        self.assertEqual(preflight.classify(OPTIONS), 'emulator_only')
        self.assertEqual(discovery.entity_count(OPTIONS), 58)
        layout, _, _ = composition.layout(OPTIONS)
        for name, (start, end) in reclaim.POST.items():
            pos, size = layout[name]
            self.assertEqual(pos, hex(start))
            self.assertLessEqual(start+size, end)
        self.assertEqual(len(regulation.payload(dict(OPTIONS, grid_import_w=0))), 100)

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232')
    def test_workshop(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        fields = {k: OPTIONS[k] for k in ('mqtt_host', 'mqtt_port', 'mqtt_publish_interval_s',
                                         'balance_alert_mv', 'default_schedule_w', *regulation.KEYS)}
        with ZipFile(BytesIO(workshop.bundle(stock, urlencode(dict(fields, preset='live-control'))))) as z:
            self.assertEqual(json.loads(z.read('recipe.json')), OPTIONS)
            image = build.build(stock, OPTIONS)[0]
            self.assertEqual(z.read('patched.bin'), image)
            self.assertEqual(len(image), len(stock))
            self.assertEqual(image[0x13dea:0x13df0], bytes.fromhex('10b100bf00bf'))
            self.assertEqual(image[:0x7004], stock[:0x7004])

    @unittest.skipUnless(shutil.which('arm-none-eabi-as'), 'requires ARM assembler')
    def test_assembly(self):
        with tempfile.TemporaryDirectory() as work:
            obj, raw = Path(work)/'live.o', Path(work)/'live.bin'
            subprocess.run(['arm-none-eabi-as', '--defsym', 'LIVE=1',
                            ROOT/'devices/b2500/native/regulation.s', '-o', obj], check=True)
            subprocess.run(['arm-none-eabi-objcopy', '-j', '.text', '-O', 'binary', obj, raw], check=True)
            self.assertEqual(raw.read_bytes(), regulation.LIVE_TEMPLATE)


class Policy(unittest.TestCase):
    def setUp(self):
        try:
            import unicorn as uc
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest('requires Unicorn')
        self.reg = a
        vm = self.vm = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_MCLASS | uc.UC_MODE_THUMB)
        vm.mem_map(FLASH, 0x30000)
        vm.mem_map(0x20000000, 0x20000)
        self.end = FLASH + 0x2fff0
        vm.reg_write(a.UC_ARM_REG_SP, 0x20006000)
        for name, (pos, _) in reclaim.POST.items():
            vm.mem_write(FLASH + pos, discovery.sections(live=True)[name])
        vm.mem_write(FLASH + regulation.BASE, regulation.payload(OPTIONS))
        vm.mem_write(FLASH + 0x2f020, bytes([30, 0, 0, 0]))
        vm.mem_write(FLASH + 0x7b8e, bytes.fromhex('12207047'))  # stub stock atoi returns 18

    def execute(self, offset, arg):
        vm, a = self.vm, self.reg
        vm.reg_write(a.UC_ARM_REG_R0, arg)
        vm.reg_write(a.UC_ARM_REG_LR, self.end | 1)
        vm.emu_start(FLASH + offset + 1, self.end, count=256)
        self.assertEqual(vm.reg_read(a.UC_ARM_REG_PC), self.end)
        self.assertEqual(vm.reg_read(a.UC_ARM_REG_SP), 0x20006000)
        return vm.reg_read(a.UC_ARM_REG_R0)

    def send(self, command, suffix=b'"\r\n\0', size=None):
        data = command.encode()
        self.vm.mem_write(0x20007d20, (len(data) if size is None else size).to_bytes(2, 'little'))
        self.vm.mem_write(0x2000fa60, data + suffix)
        return self.execute(0x14590, 0x2000fa63)

    def correction(self, watts, phase=4):
        self.vm.mem_write(0x20008aa3+12, bytes([phase, 0, 0, 1]))
        self.vm.reg_write(self.reg.UC_ARM_REG_R6, watts)
        self.execute(regulation.BASE, 0x20008aa3)
        return int.from_bytes(self.vm.reg_read(self.reg.UC_ARM_REG_R6).to_bytes(4, 'little'),
                              'little', signed=True)

    def test_range(self):
        for i in range(101):
            self.assertEqual(self.send(f'cd=90,i={i}'), 90)
            for d in range(16):
                self.assertEqual(self.send(f'cd=90,d={d}'), 90)
                self.assertEqual(self.execute(0x1454c, 0), i + (d << 16))
                self.assertEqual(self.correction(i+d), 0)
                self.assertEqual(self.correction(i+d+1), d+1)
                self.assertEqual(self.correction(-30), -30-i)
                self.assertEqual(self.correction(250, phase=8), 250)

    def test_errors(self):
        self.send('cd=90,i=75')
        for bad in ('i=-1','i=+1','i=101','i=2x','i=03','i=','d=16','d=400','a=1','d=0,','i=1"'):
            self.send('cd=90,'+bad)
        self.send('cd=90,i=55', suffix=b'!\r\n\0')
        self.send('cd=90,i=55', size=9)
        self.assertEqual(self.send('cd=18,md=1'), 18)
        self.assertEqual(self.execute(0x1454c, 0), 75)
        word = int.from_bytes(self.vm.mem_read(SESSION, 4), 'little')
        for bit in range(32):
            self.vm.mem_write(SESSION, (word ^ (1 << bit)).to_bytes(4, 'little'))
            self.assertEqual(self.execute(0x1454c, 0), 30)
        self.vm.mem_write(SESSION, bytes(4))
        self.assertEqual(self.correction(55), 25)
