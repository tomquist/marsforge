"""Guard the complete B2500 web allocation, including unused slot capacity."""
import os
from pathlib import Path
from struct import unpack_from
import unittest

from devices.b2500 import web_space
from devices.b2500.balance import _call
from devices.b2500.build import apply, checksum
from devices.b2500.profile.targets import BASIC, LOCAL
from devices.b2500.relay import FLASH, HOOKS


class WebSpace(unittest.TestCase):
    def test_capacity(self):
        for target, total in ((BASIC, 5772), (LOCAL, 5088)):
            slots = web_space.layout(target)
            self.assertEqual(sum(size for _, size in slots.values()), total)
            end = 0x7800
            for pos, size in sorted(slots.values()):
                self.assertEqual(pos % 4, 0)
                self.assertGreaterEqual(pos, end)
                end = pos+size
            self.assertEqual(end, 0x30000)

    def test_unknown_image(self):
        with self.assertRaises(ValueError):
            list(web_space.edits(bytes(0x30000), {'post': b'abc'}))

    def exercise(self, name, target):
        if not os.getenv(name):
            self.skipTest(f'requires {name}')
        stock = Path(os.environ[name]).read_bytes()
        slots = web_space.layout(target)
        sections = {key: bytes([i])*size for i, (key, (_, size)) in enumerate(slots.items(), 1)}
        patched = apply(stock, list(web_space.edits(stock, sections)))
        self.assertEqual(len(patched), len(stock))
        self.assertEqual(patched[:0x7000], stock[:0x7000])
        self.assertEqual(patched[0x7004:0x7008], checksum(patched))
        self.assertEqual(patched[0x7800:0x7998], stock[0x7800:0x7998])
        for key, (pos, size) in slots.items():
            self.assertEqual(patched[pos:pos+size], sections[key])
            with self.assertRaises(ValueError):
                list(web_space.edits(stock, {key: sections[key] + b'x'}))
        for bad in ({'other': b'abc'}, {'post': 4}):
            with self.assertRaises(ValueError):
                list(web_space.edits(stock, bad))

        start, length = slots['post']
        fault = start+length
        self.assertEqual(unpack_from('<I', stock, 0x780c)[0], FLASH+fault+1)
        self.assertEqual(patched[fault:fault+4], bytes.fromhex('00bffee7'))
        site = HOOKS[target.sha256].post_call
        self.assertEqual(stock[site:site+4], _call(site, start))
        self.assertEqual(patched[site:site+4], bytes.fromhex('00bf00bf'))

        # Check all literal references to the retired report strings
        # including both pointers to the shared POST format.
        urls = target.communications.urls
        refs = []
        for pos in range(len(stock)-3):
            offset = unpack_from('<I', stock, pos)[0] - FLASH
            if urls[0] <= offset < urls[-1]:
                self.assertTrue(start <= pos <= fault-4)
                refs.append(offset)
        upload = target.binding.telemetry.upload_format
        self.assertCountEqual(refs, [*urls[:-1], upload, upload])
        # Preserve every byte of telemetry, date URL and startup tables.
        telemetry = sum(slots['packed'])
        self.assertEqual(patched[telemetry:urls[0]], stock[telemetry:urls[0]])
        tail = slots['tail'][0]
        self.assertEqual(patched[urls[-1]:tail], stock[urls[-1]:tail])
        self.assertTrue(all(x == 255 for x in stock[tail:]))

    def test_v230(self):
        self.exercise('B2500_V230', BASIC)

    def test_v232(self):
        self.exercise('B2500_STOCK', LOCAL)
