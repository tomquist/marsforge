import json
import os
from pathlib import Path
import tempfile
import unittest

from devices.b2500.bridge import Adapter, decode, snapshot
from devices.b2500.meter import fixture


class TestMeter(unittest.TestCase):
    def test_signed_power(self):
        for source in ("shelly-em", "shelly-3em", "shelly-pro", "ha"):
            with self.subTest(source=source):
                self.assertEqual(decode(source, fixture(source, -500, 60), 60), (-500, 0, 0))
        data = {"emeters": [{"power": 1}, {"power": 2}, {"power": -3}]}
        self.assertEqual(decode("shelly-3em", data, 60), (1, 2, -3))
        self.assertEqual(decode("shelly-em", data, 60), (1, 0, 0))

    def test_reject_stale_and_invalid(self):
        for now in (59, 66):
            with self.assertRaises(ValueError):
                decode("ha", fixture("ha", 5, 60), now)
        for value in ("unavailable", "unknown", "nan", "-inf", "1000"):
            with self.assertRaises(ValueError):
                decode("ha", dict(fixture("ha", 5, 60), state=value), 60)
        for bad in [{"power": 1, "is_valid": False}, {"power": True}, {"power": 1e6}]:
            with self.assertRaises(ValueError):
                decode("shelly-em", {"emeters": [bad]}, 60)

    def test_stale_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "grid.json"
            path.write_text(json.dumps(fixture("shelly-pro", 400, 60)))
            os.utime(path, (60, 60))
            self.assertEqual(snapshot(path, "shelly-pro", 61), (400, 0, 0))
            with self.assertRaises(ValueError):
                snapshot(path, "shelly-pro", 66)

    def test_v232_wire(self):
        try:
            from marsemu.plant.venus3_cli import ct_fields
        except ImportError:
            self.skipTest("requires Marsemu")
        # HMA-1 V232 discovery frame, with a space-padded checksum.
        poll = b"\x01\x0249|HMA-1|c8478c000002|HME-4|000000000000|0|0\x03 d"
        now = 60
        adapter = Adapter(lambda: decode("ha", fixture("ha", -120, 60), now),
                          "112233445566", "c8478c000002")
        fields = ct_fields(adapter(poll, None))
        self.assertEqual(fields[:8], ["HME-4", "112233445566", "HMA-1", "c8478c000002",
                                      "-120", "0", "0", "-120"])
        self.assertIsNone(adapter(poll[:-1] + b"f", None))
        adapter.battery_mac = "c8478c000000"
        self.assertIsNone(adapter(poll, None))
        adapter.battery_mac = "c8478c000002"
        now += 6
        self.assertIsNone(adapter(poll, None))
        self.assertEqual(adapter.replies, 1)
