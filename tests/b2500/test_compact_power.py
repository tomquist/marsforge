"""Execute the full V230.7 selector, stock conversion and reclaimed sections."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from devices.b2500 import build, reclaim, regulation
from devices.b2500.profile.targets import BASIC

ROOT = Path(__file__).parents[2]
OPTIONS = build.read_json(ROOT / 'recipes/b2500/adaptive.json')
FLASH = 0x08000000


class CompactPower(unittest.TestCase):
    @unittest.skipUnless(shutil.which('arm-none-eabi-as') and shutil.which('arm-none-eabi-objcopy'),
                         'requires the ARM embedded toolchain')
    def test_assembly(self):
        with tempfile.TemporaryDirectory() as work:
            obj, raw = Path(work)/'policy.o', Path(work)/'policy.bin'
            subprocess.run(['arm-none-eabi-as', '--defsym', 'COMPACT=1',
                            ROOT/'devices/b2500/native/regulation.s', '-o', obj], check=True)
            subprocess.run(['arm-none-eabi-objcopy', '-j', '.text', '-O', 'binary', obj, raw], check=True)
            self.assertEqual(raw.read_bytes(), regulation.COMPACT_TEMPLATE)

    def test_local_setup(self):
        from tools.regulation_trial import setup_meter
        from devices.b2500.local_json import RUNTIME
        listeners = {}
        control = SimpleNamespace(on=listeners.__setitem__)
        device = SimpleNamespace(control=control, time=30)
        client = []
        # The client adds its status listener after subscription.
        emulator = SimpleNamespace(configure_self_consumption=lambda _device: None)
        with patch.dict('sys.modules', marsemu=emulator):
            observed = setup_meter(device)
        control.on('mqtt_publish', lambda topic, payload: client.append(payload))
        row = [1] + [0]*len(RUNTIME)
        row[RUNTIME.index('md') + 1] = 1
        row[RUNTIME.index('ct_t') + 1] = 3
        listeners['mqtt_publish']('test', json.dumps(row).encode())
        listeners['mqtt_publish']('test', b'unchanged')
        self.assertIn(b',md=1,', client[0])
        self.assertIn(b',ct_t=3,', client[0])
        self.assertEqual(client[1], b'unchanged')
        self.assertEqual(observed, [[30, 1, 3]])
        self.assertEqual(control.on, listeners.__setitem__)

    def test_strict_power(self):
        from tools.regulation_trial import STEPS, UID, validate
        from devices.b2500.verify import strict_delta
        from .test_profiles import PORTS
        directory = ROOT / 'verification/b2500/compact-mqtt'
        baseline = None
        for trace, sha in (
                ('isolated', '3dba0aba4e546034543cda51c93c3baa5b83d1b07faa1651e1749a864088e146'),
                ('regulation', PORTS['adaptive']),
                ('regulation-numeric', PORTS['adaptive'])):
            data = build.read_json(directory / (trace + '.json'))
            self.assertEqual(data['revision'], '3d018331450172459a3811da10e9a695edf0781b')
            self.assertEqual((data['uid'], data['seed']), (UID, 0))
            self.assertEqual(data['steps'], [list(step) for step in STEPS])
            self.assertEqual(data['settings'], {key: OPTIONS[key] for key in regulation.KEYS})
            self.assertEqual(data['stock']['image'], BASIC.sha256)
            self.assertEqual(data['candidate']['image'], sha)
            if baseline is not None:
                self.assertEqual(data['stock'], baseline)
            baseline = data['stock']
            diagnostics = strict_delta(baseline, data['candidate'])
            # Record the legacy setup client's repeated writes and UART loss
            # separately from the isolated helper's clean comparison.
            self.assertEqual([(v['kind'], v['stock_count'], v['count']) for v in diagnostics],
                             [('uart', 0, 2)] if trace == 'regulation' else [])
            self.assertEqual(baseline['polls'][-1], 58)
            self.assertEqual(data['candidate']['polls'][-1], 51 if trace == 'regulation' else 58)
            if trace == 'regulation-numeric':
                self.assertIs(data['numeric_setup'], True)
                confirmed = [t for t, mode, meter in data['candidate']['readback'] if (mode, meter) == (1, 3)]
                self.assertTrue(confirmed and confirmed[0] < STEPS[1][0])
            validate(data)

    def test_allocation(self):
        area = reclaim.layout(BASIC)
        self.assertEqual((area.base, area.end), (0x2e954, 0x2ee10))
        self.assertEqual((area.cloud_base, area.cloud_end), (0x14470, 0x14606))
        loc, _, _ = reclaim.allocate({'first': bytes(1212), 'second': bytes(406)}, target=BASIC)
        self.assertEqual(loc, {'first': area.base, 'second': area.cloud_base})
        with self.assertRaises(ValueError):
            reclaim.allocate({'first': bytes(1213)}, target=BASIC)
        with self.assertRaises(ValueError):
            regulation.payload(dict(OPTIONS, live_grid=True), BASIC)


@unittest.skipUnless(os.getenv('B2500_V230') and importlib.util.find_spec('unicorn'),
                     'requires exact V230.7 image and Unicorn')
class CompactExecution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stock = Path(os.environ['B2500_V230']).read_bytes()
        cls.image = build.build(cls.stock, dict(OPTIONS, grid_deadband_w=10, grid_ramp_w=200))[0]

    def cpu(self, image):
        import unicorn as uc
        from unicorn import arm_const as arm
        m = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        m.mem_map(FLASH, 0x30000)
        m.mem_write(FLASH, image)
        m.mem_map(0x20000000, 0x10000)
        m.reg_write(arm.UC_ARM_REG_SP, 0x20010000)
        return m

    def test_no_bias(self):
        self.assertEqual(list(regulation.edits(self.stock, {k: 0 for k in regulation.KEYS})), [])

    def test_restore(self):
        from unicorn import arm_const as arm

        def execute(image):
            m = self.cpu(image)
            m.mem_write(0x20000000, b'\xa5' * 65536)
            m.emu_start(0x08016311, 0x08016334, count=100000)
            self.assertEqual(m.reg_read(arm.UC_ARM_REG_PC), 0x08016334)
            self.assertEqual(m.reg_read(arm.UC_ARM_REG_SP), 0x2000FFF8)
            return m.mem_read(0x20000000, 0xFF00)

        # Boolean result only. Never print provisioning data.
        self.assertTrue(execute(self.stock) == execute(self.image))

    def test_dispatch(self):
        def jump(image, pos):
            insn = int.from_bytes(image[pos:pos+2], 'little')
            return pos + 4 + 2 * (insn & (0xff if insn >> 12 == 0xd else 0x7ff))

        for pos in (0x1444c, 0x14454, 0x1445c):
            self.assertEqual(jump(self.image, jump(self.image, pos)),
                             jump(self.stock, jump(self.stock, pos)))
        for i in range(7):
            old = 0x14318 + self.stock[0x14318 + i]*2
            new = 0x14318 + self.image[0x14318 + i]*2
            if i in (4, 6):
                self.assertEqual(jump(self.stock, old), jump(self.image, new))
            else:
                self.assertEqual(old, new)
        self.assertEqual(jump(self.image, 0x14468), 0x14606)

    def test_complete_selector(self):
        from unicorn import arm_const as arm
        stock, tuned = self.cpu(self.stock), self.cpu(self.image)
        cfg = 0x20008a97

        def execute(m, reading, phase=0, adaptive=1, mode=4, split=0, count=1):
            m.mem_write(cfg + 12, bytes([mode, 0, 0, adaptive]))
            m.mem_write(cfg + 84, struct.pack('<H', 350))
            m.mem_write(cfg + 108, bytes([split, count]))
            m.mem_write(cfg + 118, struct.pack('<HH', 800, 50))
            m.mem_write(0x2000f954, bytes([int(phase == 4), 65 + phase % 4]))
            meter = [71, 72, 73, 74]
            meter[min(phase, 3)] = reading
            data = struct.pack('<4h', *meter)
            m.mem_write(0x20007d6a, data)
            m.reg_write(arm.UC_ARM_REG_LR, 0x0802fff1)
            m.emu_start(0x0802a549, 0x0802fff0, count=200)
            self.assertEqual(m.reg_read(arm.UC_ARM_REG_PC), 0x0802fff0)
            self.assertEqual(m.reg_read(arm.UC_ARM_REG_SP), 0x20010000)
            self.assertEqual(m.mem_read(0x20007d6a, 8), data)
            return struct.unpack('<H', m.mem_read(cfg + 84, 2))[0]

        for phase in range(5):
            for watts, expected in [(-8193, -8193), (-50, -80), (0, -30), (29, -1), (40, 0),
                                    (41, 11), (229, 199), (230, 200), (450, 200), (8193, 8193)]:
                self.assertEqual(execute(tuned, watts, phase), execute(stock, expected, phase))
        for bypass in [dict(mode=5), dict(mode=12), dict(adaptive=0), dict(split=1), dict(count=2)]:
            self.assertEqual(execute(tuned, 60, **bypass), execute(stock, 60, **bypass))
