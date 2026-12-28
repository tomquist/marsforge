"""Exercise the HMA-1 read-only balancing estimator, including the linked Thumb code."""
import json
import struct
import unittest

from devices.b2500 import discovery, local_json, monitor, balance_forecast, reclaim
from devices.b2500.profile.targets import BASIC, LOCAL


def frame(main, mask=0):
    return [13, *main, *([0]*34), mask, 131]


class BalanceTests(unittest.TestCase):
    def test_patch_alert(self):
        blob = discovery.sections(extended=True)['balance_forecast']
        for value in (1, 50, 500):
            patched = balance_forecast.configure(blob, {'balance_alert_mv': value})
            self.assertEqual(patched, blob[:-2] + value.to_bytes(2, 'little'))
        for invalid in (False, True, 0, '30', 1.5, 501):
            with self.assertRaises(ValueError):
                balance_forecast.configure(blob, {'balance_alert_mv': invalid})
        with self.assertRaises(ValueError):
            balance_forecast.configure(blob[:-1], {})

    def test_settings_readback(self):
        base = [1] + [0] * len(local_json.RUNTIME)
        self.assertNotIn('forge_version', monitor.decode(json.dumps(base))[1])
        _, fields = monitor.decode(json.dumps(base + [5, 30, 5, 200, 70]))
        self.assertEqual(fields['forge_version'], 5)
        self.assertEqual(fields['grid_import_w'], 30)
        self.assertEqual(fields['grid_deadband_w'], 5)
        self.assertEqual(fields['grid_ramp_w'], 200)
        self.assertEqual(fields['balance_alert_mv'], 70)
        for invalid in ([5, 0, 0, 0, 0], [5, 0, 0, 30, 50], [5, 101, 0, 0, 50], [7, 0, 0, 0, 50]):
            with self.assertRaises(ValueError):
                monitor.decode(json.dumps(base + invalid))

    def test_frames(self):
        base = frame([3300]*13 + [3560])
        for length in (49, 51):
            self.assertNotIn('balance_alert', local_json.unpack(json.dumps(base[:length])))
        _, values = monitor.decode(json.dumps(base + [0, 3500, 8192, 1]))
        self.assertEqual(values['estimated_cells'], '14')
        self.assertEqual(values['balance_host'], 'OFF')
        self.assertEqual(values['balance_alert'], 'ON')
        self.assertEqual(values['balance_bits'], 'None')
        for bad in ([0], [1, 3500, 16384, 0], [0, 3501, 8, 1], [2, 3500, 0, 1], [0, 3500, 0, -1]):
            with self.assertRaises(ValueError):
                monitor.decode(json.dumps(base + bad))

    def native(self, row, cfg=0x6e, trips=0, failed=0, level=50, detail=False, target=LOCAL):
        try:
            import unicorn as uc
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest('requires Unicorn')
        cpu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
        layout = target.binding.telemetry
        entry = 0x08000000 + reclaim.layout(target).base
        sp, end = 0x20001000, 0x0802fff0
        if target is LOCAL:
            buf, cache, pack, cells = 0x2000dfad, 0x200089c0, 0x2000abef, 0x0801af78
        else:
            buf, cache, pack, cells = 0x2000dfa1, 0x200089b4, 0x2000abe3, 0x0801ad2c
        cpu.mem_map(0x08000000, 0x30000)
        cpu.mem_map(0x20000000, 0x10000)
        blob = discovery.sections(extended=True, detail=detail, target=target)['balance_forecast']
        cpu.mem_write(entry, balance_forecast.configure(blob, {'balance_alert_mv': level}))
        cpu.mem_write(cache, bytes([cfg]) + bytes(7) + bytes([175]))
        cpu.mem_write(pack + 1, bytes([failed]))
        cpu.mem_write(pack + 0x4e, bytes([trips]))
        cpu.mem_write(buf, json.dumps(row, separators=(',', ':')).encode() + b'\0')
        cpu.reg_write(a.UC_ARM_REG_SP, sp)
        cpu.reg_write(a.UC_ARM_REG_LR, end | 1)
        cpu.reg_write(a.UC_ARM_REG_R0, buf)
        # Preload the formatter result. Only the three expected functions exist.
        length, fmt = 0x08007b34, 0x08000000 + layout.sprintf
        for address in (cells, length, fmt):
            cpu.mem_write(address, b'\x70\x47')

        def intercept(m, addr, _, __):
            if addr == length:
                m.reg_write(a.UC_ARM_REG_R0, m.mem_read(buf, 1024).index(0))
            elif addr == fmt:
                args = tuple(m.reg_read(r) for r in (a.UC_ARM_REG_R2, a.UC_ARM_REG_R3))
                size = 6 if detail else 2
                args += struct.unpack('<' + 'I'*size, m.mem_read(m.reg_read(a.UC_ARM_REG_SP), 4*size))
                template = bytes(m.mem_read(m.reg_read(a.UC_ARM_REG_R1), 32)).split(b'\0')[0]
                m.mem_write(m.reg_read(a.UC_ARM_REG_R0), template % args + b'\0')

        writes = []
        cpu.hook_add(uc.UC_HOOK_CODE, intercept)
        cpu.hook_add(uc.UC_HOOK_MEM_WRITE, lambda m, typ, address, size, value, ctx: writes.append(address))
        cpu.emu_start(entry | 1, end, count=10000)
        self.assertEqual(cpu.reg_read(a.UC_ARM_REG_PC), end)
        self.assertEqual(cpu.reg_read(a.UC_ARM_REG_SP), sp)
        self.assertTrue(all(sp - 128 <= pos < sp for pos in writes))
        return json.loads(bytes(cpu.mem_read(buf, cpu.reg_read(a.UC_ARM_REG_R0))))

    def test_detail(self):
        base = frame([3540]*12 + [3500, 3300])
        for flags in range(16):
            row = self.native(base, trips=flags, detail=True)
            self.assertEqual(row, base + [0, 3500, 0 if flags else 4095, 1,
                                          flags, 3300, 3540, 0 if flags else 12])
            self.assertEqual(monitor.decode(json.dumps(row))[1]['balance_thermal'], flags)
        for i in range(1, 5):
            bad = row.copy()
            bad[-i] += 1
            with self.assertRaises(ValueError):
                monitor.decode(json.dumps(bad))
        self.assertEqual(self.native(base, detail=True, failed=128), base)

    def test_compact_estimator(self):
        base = frame([3500]*13 + [3550], 0xc108)
        self.assertEqual(self.native(base, target=BASIC), base + [0, 3500, 8192, 1])
        self.assertEqual(self.native(base, target=BASIC, level=51), base + [0, 3500, 8192, 0])
        self.assertEqual(self.native(base, target=BASIC, cfg=0x7e), base + [1, 3500, 264, 1])
        for bit in (1, 2, 4, 8):
            self.assertEqual(self.native(base, target=BASIC, trips=bit), base + [0, 3500, 0, 1])
        self.assertEqual(self.native(base, target=BASIC, failed=128), base)

    def test_native_boundaries(self):
        base = frame([3500]*13 + [3550], 0xc108)
        self.assertEqual(self.native(base), base + [0, 3500, 8192, 1])
        self.assertEqual(self.native(base, level=51), base + [0, 3500, 8192, 0])
        self.assertEqual(self.native(base, cfg=0x7e), base + [1, 3500, 264, 1])
        for bit in (1, 2, 4, 8):
            self.assertEqual(self.native(base, trips=bit), base + [0, 3500, 0, 1])
        self.assertEqual(self.native(base, cfg=0x7e, trips=2), base + [1, 3500, 0, 1])
        self.assertEqual(self.native(base, failed=0x80), base)
        self.assertEqual(self.native(base, cfg=0x6d), base)
        for bad in (base[:-2], frame([0]+[3300]*13), frame([65536]*14)):
            self.assertEqual(self.native(bad), bad)

    def test_strict_thermal_capture(self):
        from pathlib import Path
        capture = Path(__file__).parents[2] / 'verification/b2500/v5/thermal.json'
        result = json.loads(capture.read_text())
        baseline, patched = result['stock'], result['candidate']
        self.assertEqual(result['issues'], [])
        self.assertEqual(balance_forecast.thermal_issues(baseline, patched, 50), [])
        for change in (dict(strict=False), dict(balance_writes=[[32, 65, 1]]),
                       dict(violations=[]), dict(seed=19), dict(reports=[])):
            self.assertTrue(balance_forecast.thermal_issues(baseline, dict(patched, **change), 50))
        patched['reports'][0]['fields'][4] ^= 8
        self.assertTrue(balance_forecast.thermal_issues(baseline, patched, 50))
