import os
from pathlib import Path
import tempfile
import unittest

from devices.b2500 import build, profile, programmer


def replay(data, encoded):
    output = bytearray(data)
    for line in encoded.splitlines():
        raw = bytes.fromhex(line[1:])
        if line[0] != ':' or len(raw) != raw[0] + 5 or sum(raw) % 256:
            raise ValueError('bad Intel HEX')
        payload = raw[4:-1]
        if raw[3] == 4:
            bank = int.from_bytes(payload, 'big') << 16
        elif raw[3] == 0:
            addr = bank + int.from_bytes(raw[1:3], 'big') - programmer.BASE
            output[addr:addr+len(payload)] = payload
        elif raw[3] == 1:
            return bytes(output)
    raise ValueError('missing EOF')


class GuardTests(unittest.TestCase):
    def test_bad_image(self):
        with self.assertRaises(ValueError):
            build.build(bytes(profile.SIZE), {'mqtt_host': 'lab.test'})

    def test_ranges(self):
        p = profile.APP
        image = bytes(profile.SIZE)
        edit = p, bytes(2), b'ab'
        for changes in [[edit, edit], [(p-1, bytes(2), b'ab')], [(p, b'x', b'y')],
                        [(p, bytes(1), b'ab')], [(len(image), b'a', b'b')]]:
            with self.assertRaises(ValueError):
                build.apply(image, changes)

    def test_invalid_network(self):
        for value in ['a.%s', 'a"', 'a\r\n', 'a..b', 'x'*64, '-lab', True, None, '']:
            with self.assertRaises(ValueError):
                list(profile.network(b'', dict(mqtt_host=value)))
        for port in [0, -1, 65536, 1.5, True]:
            with self.assertRaises(ValueError):
                list(profile.network(b'', dict(mqtt_host='localhost', mqtt_port=port)))
        with self.assertRaises(ValueError):
            list(profile.network(b'', dict(mqtt_port=8883)))
        with self.assertRaises(ValueError):
            build.unique([('a', 1), ('a', 2)])

    def test_hex_banks(self):
        original = bytes(programmer.FLASH)
        pages = [0x7000, 0x10000, 0x2f800]
        expected = bytearray(original)
        for i in pages:
            expected[i:i+2048] = bytes(range(256))*8
        self.assertEqual(replay(original, programmer.hex_image(expected, pages)), expected)


@unittest.skipUnless(os.getenv('B2500_STOCK'), 'set B2500_STOCK to the V232 file')
class StockTests(unittest.TestCase):
    def setUp(self):
        self.stock = Path(os.environ['B2500_STOCK']).read_bytes()
        options = build.read_json(Path(__file__).parents[2] / 'recipes/b2500/lab.json')
        self.patched, manifest = build.build(self.stock, options)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / 'lab'
        build.save(self.directory, self.stock, self.patched, manifest)

    def test_layout(self):
        self.assertEqual(len(self.patched), profile.SIZE)
        self.assertEqual(self.stock[:0x7004], self.patched[:0x7004])
        self.assertEqual(self.stock[0x7008:0x7800], self.patched[0x7008:0x7800])
        for image in (self.stock, self.patched):
            self.assertEqual(image[0x7004:0x7008], build.checksum(image))
        self.assertEqual(self.patched.count(b'.lab.test/'), 5)
        self.assertNotIn(b'hamedata.com', self.patched)
        self.assertEqual(build.digest(self.patched),
                         '098cc4c6705ed9742bff6ce6403bb9057628a91ab2f91c6eed2c6e298434d876')

    def test_install_restore_and_tamper(self):
        path = self.directory / 'active.bin'
        build.activate(self.directory)
        self.assertEqual(path.read_bytes(), self.patched)
        build.activate(self.directory, rollback=True)
        self.assertEqual(path.read_bytes(), self.stock)
        path.write_bytes(b'unknown')
        with self.assertRaises(ValueError):
            build.activate(self.directory)
        (self.directory / 'patched.bin').write_bytes(self.stock)
        with self.assertRaises(ValueError):
            build.check(self.directory)

    def test_programmer(self):
        backup = self.stock + bytes(range(256))*256
        image, pages = programmer.prepare(self.directory, backup)
        installed = replay(backup, programmer.hex_image(image, pages))
        self.assertEqual(installed, self.patched + backup[profile.SIZE:])
        self.assertEqual(replay(installed, programmer.hex_image(backup, pages)), backup)
        for bad in [self.stock, image]:
            with self.assertRaises(ValueError):
                programmer.prepare(self.directory, bad)
