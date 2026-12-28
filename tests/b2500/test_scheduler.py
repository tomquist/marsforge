"""Run the linked foreground task with the stock calls stubbed in Unicorn."""
import unittest

from devices.b2500.discovery import sections
from devices.b2500.profile.targets import BASIC, LOCAL


class SchedulerTests(unittest.TestCase):
    target = LOCAL
    functions = (0x0801ACA4, 0x08026B54, 0x08007B34, 0x08024C54,
                 0x0801B850, 0x0801AF78, 0x0801B3E8)
    radio_shift = 0

    def address(self, offset):
        # The millisecond counter precedes the relocated radio state.
        return 0x20000000 + offset + (self.radio_shift if offset >= 0x7C00 else 0)

    def setUp(self):
        try:
            from unicorn import Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
            from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_SP, UC_ARM_REG_PC
        except ImportError:
            self.skipTest('requires Unicorn')
        self.cpu = cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.lr, self.pc = UC_ARM_REG_LR, UC_ARM_REG_PC
        cpu.mem_map(0x08000000, 0x30000)
        cpu.mem_map(0x20000000, 0x20000)
        cpu.reg_write(UC_ARM_REG_SP, 0x2001F000)
        layout = self.target.binding.telemetry
        self.entry = 0x08000000 + layout.upload_format + 8
        cpu.mem_write(self.entry, sections(target=self.target)['task'])
        # Stock task, format, length and UART send all return immediately.
        for address in self.functions:
            cpu.mem_write(address, b'\x70\x47')
        for address, value in [(0x7C8E, 1), (0x7C90, 4), (0x7D2D, 3), (0x7D34, 2),
                               (0x7D7E, 8), (0xE3A6, 3)]:
            self.put(address, value)
        cpu.mem_write(self.address(0xD826), b'a'*32 + b'\0')
        cpu.mem_write(self.address(0xDD35), b'a'*32 + b'/')
        cpu.mem_write(0x08000000 + layout.gate + 24, (625).to_bytes(2, 'little'))

    def put(self, offset, value, size=1):
        self.cpu.mem_write(self.address(offset), value.to_bytes(size, 'little'))

    def get(self, offset, size=1):
        return int.from_bytes(self.cpu.mem_read(self.address(offset), size), 'little')

    def attempt(self, elapsed, allowed, now=2000, age=625):
        self.put(0x7872, now, 2)
        self.put(0x7D92, (now-elapsed) & 65535, 2)
        self.put(0xE3A4, (now-age) & 65535, 2)
        self.put(0x7C9C, 0)
        self.put(0x7C9E, 0, 2)
        slot = self.get(0xE3A6)
        radio = self.cpu.mem_read(self.address(0x7D00), 256)
        self.cpu.reg_write(self.lr, 0x08001001)
        self.cpu.emu_start(self.entry + 1, 0x08001000, count=2000)
        self.assertEqual(self.cpu.reg_read(self.pc), 0x08001000)
        self.assertEqual(radio, self.cpu.mem_read(self.address(0x7D00), 256))
        self.assertEqual(self.get(0x7C9C), int(allowed))
        self.assertEqual(self.get(0xE3A6), slot + int(allowed))
        if not allowed:
            self.assertEqual(self.get(0xE3A4, 2), (now-age) & 65535)
            self.assertEqual(self.get(0x7C9E, 2), 0)

    def test_idle_deadline_and_wrap(self):
        self.attempt(740, True)
        self.attempt(741, False)
        self.attempt(650, True, now=400)
        self.assertNotEqual(self.get(0x7C9E, 2), 0)
        self.attempt(800, False, now=300)
        self.attempt(400, False, now=400)  # timer not started

    def test_missing_meter(self):
        self.put(0x7D7E, 3)
        for elapsed, allowed in [(499, False), (500, True), (2500, True), (2501, False)]:
            self.attempt(elapsed, allowed)

    def test_pending_work(self):
        for offset, value in [(0x7D7E, 5), (0x7D7E, 7), (0x7DBC, 1),
                              (0x7DC6, 90), (0x7DA3, 9), (0x7DA3, 13)]:
            old = self.get(offset)
            self.put(offset, value)
            self.attempt(300, False)
            self.put(offset, old)

    def test_deferral_does_not_accumulate(self):
        self.attempt(300, False, age=624)
        self.attempt(300, True, age=950)
        self.assertEqual(self.get(0xE3A4, 2), 1675)
        self.attempt(300, True, age=1500)
        self.assertEqual(self.get(0xE3A4, 2), 2000)


class CompactSchedulerTests(SchedulerTests):
    target = BASIC
    functions = (0x0801AA58, 0x08026760, 0x08007B34, 0x08024860,
                 0x0801B604, 0x0801AD2C, 0x0801B19C)
    radio_shift = -12


class MeterImpactTests(unittest.TestCase):
    def test_paired_settling(self):
        from tools.paired import ROOT, build
        report = build.read_json(ROOT/'verification/b2500/paired.json')
        # Compare completed steps on each matched MCU, never just the average.
        deltas = [r['delta'] for r in report['comparisons'] if r['build'] == 'discovery']
        self.assertEqual(len(deltas), report['devices'])
        for delta in deltas:
            self.assertLessEqual(max(delta['elapsed_s']), 0)
            self.assertGreaterEqual(sum(delta['polls']), -1)

    def test_equal_windows(self):
        from tools import meter_cadence as cadence
        from tools.paired import ROOT, build
        folder = ROOT/'verification/b2500'
        data = build.read_json(folder/'discovery/cadence.json')
        paired = build.read_json(folder/'paired.json')
        self.assertEqual(data['marsemu'], paired['marsemu'])
        self.assertEqual(data['window_s'], [30, 90])
        images = dict(paired['images'], previous=cadence.PREVIOUS)
        self.assertEqual(len(data['runs']), 8)
        for delay in (0, 150):
            runs = {r['build']: r for r in data['runs'] if r['delay_ms'] == delay}
            self.assertEqual(set(runs), set(images))
            for name, row in runs.items():
                self.assertEqual(row['image'], images[name])
                self.assertEqual(row['uid'], cadence.ORIGINAL[0])
                times = row['times_ms']
                self.assertTrue(all(30000 <= t < 90000 for t in times))
                self.assertEqual(row['polls'], len(times))
                gaps = [b-a for a, b in zip(times, times[1:])]
                self.assertGreater(min(gaps), 0)
                self.assertEqual(row['max_gap_ms'], max(gaps))
            new = runs['discovery']
            self.assertEqual(new['configs'], 29)
            self.assertEqual(set(new['states_ms']), {'1', '13', '16'})
            self.assertGreaterEqual(new['polls'], max(runs[b]['polls'] for b in ('local', 'stock')) - 1)
            self.assertLessEqual(new['max_gap_ms'], runs['local']['max_gap_ms'] + 100)
            self.assertLess(new['max_gap_ms'], runs['previous']['max_gap_ms'])
        missing = data['missing_meter']
        self.assertEqual(missing['image'], images['discovery'])
        self.assertEqual(missing['configs'], 29)
        self.assertEqual(len(missing['states_ms']), 3)
        self.assertLess(missing['completed_ms'], 60000)
