import os
from pathlib import Path
import unittest

from devices.b2500 import balance, build, monitor


class BalanceTests(unittest.TestCase):
    def test_mask(self):
        line = Path(__file__).with_name("lab.txt").read_text().splitlines()[1].split(",bal=")[0]
        self.assertNotIn("bal", monitor.decode(line)[1])
        group, data = monitor.decode(line + ",bal=264,bstat=131")
        self.assertEqual(group, "cells")
        self.assertEqual(data["bal"], 264)
        self.assertEqual(data["balance_bits"], "4, 9")
        for key in ("charge_fet", "discharge_fet", "afe_charge"):
            self.assertEqual(data[key], "ON")
        self.assertEqual(data["afe_discharge"], "OFF")
        for invalid in ("bal=65536", "bal=-1", "bstat=256", "bstat=-1"):
            with self.assertRaises(ValueError):
                monitor.decode(line + "," + invalid)

    def test_issues(self):
        failed = dict(fixture=True, seconds=32, resets=1, fault=None, bad_crc=0,
                      replies=[], reads=[])
        self.assertTrue(balance.issues(failed))
        check = dict(failed, resets=0, reads=[dict(register="0x41", size=2, count=2)],
                     replies=[dict(reported=str(value), mask=value, bstat="3") for value in (264, 8193)])
        self.assertFalse(balance.issues(check))
        check["replies"][1]["mask"] = 0
        self.assertTrue(balance.issues(check))

    def test_guard(self):
        with self.assertRaises(ValueError):
            list(balance.edits(bytes(0x30000)))

    @unittest.skipUnless(os.environ.get("B2500_STOCK"), "needs stock V232")
    def test_patch(self):
        stock = Path(os.environ["B2500_STOCK"]).read_bytes()
        edits = list(balance.edits(stock))
        self.assertEqual([offset for offset, _, _ in edits], [0x1B0D2, 0x2FF80])
        self.assertLessEqual(len(edits[-1][2]), 128)
        self.assertEqual(edits[0][1], bytes.fromhex("ecf72ffd"))
        candidate, manifest = build.build(stock, {"balance_status": True})
        self.assertEqual(build.apply(stock, edits), candidate)
        self.assertEqual(manifest["sha256"], "dfab8cdfb83d8472a16b2017044816bf4140fc211d31dcd096a4d02f49aaf5c4")
        with self.assertRaises(ValueError):
            build.build(stock, {"balance_status": 1})
        combined, _ = build.build(stock, {"balance_status": True, "heatsink_adc": True})
        self.assertEqual(candidate[0x2FF80:], combined[0x2FF80:])


class StubTests(unittest.TestCase):
    def test_read_boundaries(self):
        """Execute added code with controlled stock function results."""
        try:
            import unicorn as uc
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest("optional Marsemu Unicorn dependency")
        image = bytearray(0x30000)
        image[0x2ACB4:0x2ACBC] = bytes.fromhex("38b5 0546 0c46 0222")
        image[0x1B0E0:0x1B0E4] = bytes.fromhex("90f60208")
        edits = list(balance.edits(image))
        for size, err in ((365, 0), (366, 0), (281, 1)):
            cpu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_THUMB | uc.UC_MODE_MCLASS)
            cpu.mem_map(0, 0x30000)
            ram = 0x20000000
            cpu.mem_map(ram, 0x10000)
            cpu.mem_write(ram + 0x786C, b"\xff")
            for addr, _, code in edits:
                cpu.mem_write(addr, code)
            for addr in (0x7B34, 0x2ACB4, 0x26B54):
                cpu.mem_write(addr, b"\x70\x47")  # bx lr
            cpu.reg_write(a.UC_ARM_REG_SP, ram + 4096)
            cpu.reg_write(a.UC_ARM_REG_R0, ram)
            cpu.reg_write(a.UC_ARM_REG_R4, ram)
            cpu.mem_write(ram, b"x" * size)
            calls = []

            def intercept(m, addr, _, __):
                if addr not in (0x7B34, 0x2ACB4, 0x26B54):
                    return
                calls.append(addr)
                self.assertEqual(m.reg_read(a.UC_ARM_REG_SP) % 8, 0)
                r0 = m.reg_read(a.UC_ARM_REG_R0)
                r1 = m.reg_read(a.UC_ARM_REG_R1)
                if addr == 0x7B34:
                    m.reg_write(a.UC_ARM_REG_R0, m.mem_read(r0, 1024).index(0))
                elif addr == 0x2ACB4:
                    self.assertEqual(r0, 0x41)
                    m.mem_write(r1, b"\xff\xff")
                    m.reg_write(a.UC_ARM_REG_R0, err)
                else:
                    self.assertEqual(r0, ram + size)
                    fmt = bytes(m.mem_read(r1, 24)).split(b"\0")[0]
                    m.mem_write(r0, fmt % (m.reg_read(a.UC_ARM_REG_R2), m.reg_read(a.UC_ARM_REG_R3)) + b"\0")

            cpu.hook_add(uc.UC_HOOK_CODE, intercept)
            cpu.emu_start(0x1B0D3, 0x1B0D6, count=100)
            self.assertEqual(cpu.reg_read(a.UC_ARM_REG_SP), ram + 4096)
            self.assertEqual(cpu.reg_read(a.UC_ARM_REG_R0), size + (20 if size == 365 else 0))
            self.assertEqual(0x2ACB4 in calls, size <= 365)
            self.assertEqual(0x26B54 in calls, size == 365)


@unittest.skipUnless(os.environ.get("B2500_STOCK"), "needs stock V232")
class NativeTests(unittest.TestCase):
    def test_native_formatter(self):
        """Execute the actual formatter, CRC, I2C driver and modeled SH367309."""
        try:
            from marsemu import B2500
            from unicorn import arm_const as a
        except ImportError:
            self.skipTest("optional Marsemu dependency")
        for local in (False, True):
            with self.subTest(local=local):
                self.check_formatter(B2500, a, local)

    def check_formatter(self, B2500, a, local):
        stock = Path(os.environ["B2500_STOCK"]).read_bytes()
        options = build.read_json(Path(__file__).parents[2] / "recipes/b2500/local.json") if local else {"balance_status": True}
        candidate, _ = build.build(stock, options)
        device = B2500(candidate)
        self.addCleanup(device.close)
        afe = device.plant.afe
        cpu = device.control.machine.uc
        # The formatter is entered directly. Supply the initialized CRC
        # table from V232 flash, a cached BSTATUS3 and synthetic cell values.
        cpu.mem_write(0x200079BC, stock[0x2FC9A:0x2FD9A])
        cpu.mem_write(0x2000786C, b"\x83")
        for i in range(14):
            cpu.mem_write(0x2000ABF6 + 2 * i, (3300 + i).to_bytes(2, "little"))
        afe.regs[0x41:0x43] = b"\x01\x08"
        dst, sp, end = 0x2000DFAD, 0x2001F000, 0x0802FFF0
        cpu.reg_write(a.UC_ARM_REG_R0, dst)
        cpu.reg_write(a.UC_ARM_REG_SP, sp)
        cpu.reg_write(a.UC_ARM_REG_LR, end | 1)
        cpu.emu_start(0x0801AF79, end, count=500000)
        self.assertEqual(cpu.reg_read(a.UC_ARM_REG_PC), end)
        self.assertEqual(cpu.reg_read(a.UC_ARM_REG_SP), sp)
        reply = cpu.mem_read(dst, 1024).split(b"\0")[0].decode("ascii")
        self.assertEqual(len(reply), cpu.reg_read(a.UC_ARM_REG_R0))
        if local:
            self.assertTrue(reply.startswith("[13,3300,3301,"))
            self.assertTrue(reply.endswith(",264,131]"))
        else:
            self.assertEqual(len(reply), 299)
            self.assertTrue(reply.endswith(",bal=264,bstat=131"))
        self.assertEqual(monitor.decode(reply)[1]["spread"], 13)
        self.assertEqual(afe.reads, {0x41: 1})
        self.assertEqual(afe.writes, {})
