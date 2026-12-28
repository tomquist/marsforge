"""Allocation, exact Thumb copy equivalence and local POST branch tests."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from devices.b2500 import build, reclaim
from devices.b2500.profile.targets import LOCAL

ROOT = Path(__file__).parents[2]
CONTROLS = build.read_json(ROOT / 'recipes/b2500/controls.json')
OPTIONS = dict(CONTROLS, reclaim_flash=True)
STOCK = os.getenv('B2500_STOCK')


class Regions(unittest.TestCase):
    def test_placement(self):
        sections = {'head': b'a'*512, 'tail': b'b'*84, 'data': b'c'*406, 'extra': b'd'*560}
        loc, payload, cloud = reclaim.allocate(sections, {'head': reclaim.BASE, 'tail': 0x2F030})
        self.assertEqual(loc['extra'], reclaim.BASE + 512)
        self.assertEqual(loc['data'], reclaim.CLOUD_BASE)
        self.assertEqual(cloud, sections['data'])
        self.assertEqual(payload, b'a'*512 + b'd'*560 + b'b'*84)
        self.assertEqual(reclaim.allocate(dict(reversed(list(sections.items()))),
                                          {'head': reclaim.BASE, 'tail': 0x2F030})[0], loc)
        _, payload, cloud = reclaim.allocate({'text': b'a'*1212, 'data': b'b'*406})
        self.assertEqual((len(payload), len(cloud)), (1212, 406))

    def test_collision(self):
        for fixed in [{'a': 0x2EC01}, {'a': reclaim.END}, {'b': True}, {'c': reclaim.BASE},
                      {'a': reclaim.BASE, 'b': reclaim.BASE + 4}]:
            with self.assertRaises(ValueError):
                reclaim.allocate({'a': b'a'*8, 'b': b'b'}, fixed)
        with self.assertRaises(ValueError):
            reclaim.allocate({'a': b'X'*1213})
        with self.assertRaises(ValueError):
            list(reclaim.edits(bytes(0x30000), OPTIONS))

    @unittest.skipUnless(shutil.which('arm-none-eabi-as'), 'requires ARM assembler')
    def test_source(self):
        with tempfile.TemporaryDirectory() as work:
            obj, raw = Path(work)/'restore.o', Path(work)/'restore.bin'
            subprocess.run(['arm-none-eabi-as', ROOT/'devices/b2500/native/reclaim.s',
                            '-o', obj], check=True)
            subprocess.run(['arm-none-eabi-objcopy', '-O', 'binary', '-j', '.text',
                            obj, raw], check=True)
            self.assertEqual(raw.read_bytes(), reclaim.CODE)


@unittest.skipUnless(STOCK, 'requires exact V232 image')
class Stock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = Path(STOCK).read_bytes()
        cls.controls = build.build(cls.stock, CONTROLS)[0]
        changes = build.detailed(cls.stock, LOCAL, CONTROLS)
        changes.extend(reclaim.edits(cls.stock, OPTIONS))
        cls.image = build.apply(cls.stock, changes)

    def test_bounds(self):
        self.assertEqual(len(self.image), len(self.stock))
        self.assertTrue(self.image[reclaim.BASE:reclaim.END] == b'\xff' * 1212)
        self.assertTrue(self.image[reclaim.CLOUD_BASE:reclaim.CLOUD_END] == b'\xff' * 406)
        for option in ('reclaim_flash', 'local_json'):
            with self.assertRaises(ValueError):
                list(reclaim.edits(self.stock, {**OPTIONS, option: 1}))
        for invalid in [dict(payload=b'x'*1213), dict(cloud=b'x'*407)]:
            with self.assertRaises(ValueError):
                list(reclaim.edits(self.stock, OPTIONS, **invalid))
        with self.assertRaises(ValueError):
            list(reclaim.edits(self.stock, dict(OPTIONS, mqtt_discovery=False), cloud=b'a'))

    @unittest.skipUnless(importlib.util.find_spec('unicorn'), 'requires Unicorn')
    def test_restore(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

        def execute(image):
            m = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            m.mem_map(0x08000000, 0x30000)
            m.mem_write(0x08000000, image)
            m.mem_map(0x20000000, 0x10000)
            m.mem_write(0x20000000, b'\xa5' * 65536)
            m.reg_write(UC_ARM_REG_SP, 0x20010000)
            m.emu_start(0x0801655D, 0x08016580, count=100000)
            self.assertEqual(m.reg_read(UC_ARM_REG_PC), 0x08016580)
            self.assertEqual(m.reg_read(UC_ARM_REG_SP), 0x2000FFF8)
            return m.mem_read(0x20000000, 0xFF00)

        # Boolean result only. Never include provisioning bytes in a test diff.
        self.assertTrue(execute(self.stock) == execute(self.image))

    def test_relocated_branches(self):
        def jump(image, pos):
            code = int.from_bytes(image[pos:pos+2], 'little')
            return pos + 4 + 2 * (code & (0xff if code >> 12 == 0xd else 0x7ff))

        for i in (0x14698, 0x146A0, 0x146A8):
            self.assertEqual(jump(self.image, jump(self.image, i)),
                             jump(self.controls, jump(self.controls, i)))
            self.assertEqual(self.image[i+1], self.controls[i+1])
        for i in range(7):
            old = 0x14564 + self.controls[0x14564+i] * 2
            new = 0x14564 + self.image[0x14564+i] * 2
            if i in (4, 6):
                self.assertEqual(jump(self.controls, old), jump(self.image, new))
            else:
                self.assertEqual(old, new)
        self.assertEqual(jump(self.image, 0x146B4), 0x14852)
        self.assertEqual(self.image[0x2F938:0x2F940], b'local=1\0')

    @unittest.skipUnless(importlib.util.find_spec('unicorn'), 'requires Unicorn')
    def test_post_body(self):
        from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_MCLASS
        from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_SP

        for image in (self.controls, self.image):
            m = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
            m.mem_map(0x08000000, 0x30000)
            m.mem_write(0x08000000, image)
            m.mem_map(0x20000000, 0x20000)
            m.reg_write(UC_ARM_REG_SP, 0x2001FE00)
            m.emu_start(0x080146B5, 0x08014C48, count=100000)
            self.assertEqual(m.reg_read(UC_ARM_REG_PC), 0x08014C48)
            self.assertEqual(m.reg_read(UC_ARM_REG_SP), 0x2001FE00)
            self.assertEqual(m.mem_read(0x2000F145, 8), b'local=1\0')
