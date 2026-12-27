import os
from pathlib import Path
import struct
import unittest

from devices.b2500 import build, ota, profile


class PackageTests(unittest.TestCase):
    def setUp(self):
        image = bytearray(profile.SIZE)
        image[ota.APP:] = bytes(range(256)) * 648
        struct.pack_into("<I", image, ota.HEADER, len(image) - ota.APP)
        image[ota.HEADER+4:ota.HEADER+8] = build.checksum(image)
        self.image = bytes(image)

    def test_application(self):
        header, app = ota.package(self.image)
        self.assertEqual(len(header), 8)
        self.assertEqual(app, self.image[0x7800:])
        self.assertEqual(len(app), 81 * ota.PAGE)
        self.assertEqual(len(app), 1296 * ota.BLOCK)

    def test_reject_bad_length_or_checksum(self):
        for invalid in (self.image[:-1], self.image + b"\xff"):
            with self.assertRaises(ValueError):
                ota.package(invalid)
        for offset in (ota.HEADER, ota.HEADER + 4, ota.APP, profile.SIZE - 1):
            with self.subTest(offset=offset):
                bad = bytearray(self.image)
                bad[offset] ^= 0x80
                with self.assertRaises(ValueError):
                    ota.package(bad)

    def test_request_and_response_format(self):
        packet = ota._frame(0x51, bytes(4 + 128))
        self.assertEqual(len(packet), 136)
        self.assertEqual(packet[:3], bytes.fromhex("73 08 51"))
        self.assertEqual(packet[-1], 0x73 ^ 8 ^ 0x51)
        self.assertEqual(ota._ack(0x52, b"\1"), bytes.fromhex("73 00 07 52 00 01 27"))
        self.assertEqual(ota._ack(0x50, b"OK"), bytes.fromhex("73 00 08 50 00 4f 4b 2f"))
        self.assertEqual(ota._ack(0x51, bytes(4)), bytes.fromhex("73 00 0a 51 00 00 00 00 00 28"))


@unittest.skipUnless(os.getenv("B2500_STOCK"), "requires B2500_STOCK V232")
class StockTests(unittest.TestCase):
    def test_reproduce_payload(self):
        stock = Path(os.environ["B2500_STOCK"]).read_bytes()
        patched, _ = build.build(stock, {"mqtt_keepalive_s": 30})
        source_header, source_app = ota.package(stock)
        target_header, target_app = ota.package(patched)
        self.assertEqual(source_header[:4], target_header[:4])
        self.assertNotEqual(source_header[4:], target_header[4:])
        self.assertNotEqual(target_app, source_app)
        self.assertEqual(stock[:ota.HEADER], patched[:ota.HEADER])
        self.assertEqual(stock[ota.HEADER+8:ota.APP], patched[ota.HEADER+8:ota.APP])
