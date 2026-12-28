"""Reproduce the exact web image from a stock MCU and private key."""
from contextlib import redirect_stderr, redirect_stdout
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from devices.b2500 import web, web_space
from devices.b2500.__main__ import main
from devices.b2500.build import checksum, digest
from devices.b2500.profile.targets import BASIC, LOCAL


class Dashboard(unittest.TestCase):
    def test_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'web.mfkey'
            main(['web-key', str(path)])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            key = path.read_text().strip()
            self.assertEqual(len(bytes.fromhex(key)), 16)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                main(['web-key', str(path)])
            self.assertEqual(key, path.read_text().strip())

    def test_fail_closed(self):
        with self.assertRaisesRegex(ValueError, '16 random'):
            web.build(b'', b'')
        with self.assertRaisesRegex(ValueError, 'V230'):
            web.build(bytes(196608), bytes(16))

    @unittest.skipUnless(shutil.which('arm-none-eabi-gcc'), 'requires ARM toolchain')
    def test_images(self):
        for name, target in [('B2500_V230', BASIC), ('B2500_STOCK', LOCAL)]:
            if not os.getenv(name):
                self.skipTest('requires both stock images')
            stock = Path(os.environ[name]).read_bytes()
            key = bytes(range(16))
            image, manifest = web.build(stock, key)
            self.assertEqual(len(image), len(stock))
            self.assertEqual(image[:0x7000], stock[:0x7000])
            self.assertEqual(image[0x7004:0x7008], checksum(image))
            self.assertEqual(manifest['sha256'], digest(image))
            self.assertEqual(manifest['stock_sha256'], target.sha256)
            self.assertIn(key.hex().encode(), image)
            slots = web_space.layout(target)
            page = b''
            for slot in ('packed', 'format'):
                start, size = slots[slot]
                self.assertLessEqual(manifest['slots'][slot], size)
                page += image[start:start+manifest['slots'][slot]]
            self.assertEqual(gzip.decompress(page), (web.ROOT/'web.html').read_bytes())
            self.assertNotIn(key.hex().encode(), gzip.decompress(page))
            with tempfile.TemporaryDirectory() as tmp:
                token = Path(tmp)/'test.mfkey'
                output = Path(tmp)/'web.bin'
                token.write_text(key.hex())
                args = ['web', os.environ[name], str(output), '--key', str(token)]
                with redirect_stdout(io.StringIO()) as out:
                    main(args)
                self.assertEqual(output.read_bytes(), image)
                self.assertEqual(output.stat().st_mode & 0o777, 0o600)
                self.assertEqual(json.loads(out.getvalue()), manifest)
                self.assertNotIn(key.hex(), out.getvalue())
                with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                    main(args)


class Telemetry(unittest.TestCase):
    def test_wire_responses(self):
        from tests.fc41d.web_peer import WebPeer
        from tests.fc41d.test_web import check
        from types import SimpleNamespace
        peer = WebPeer(SimpleNamespace(lan=SimpleNamespace(connect=lambda port: SimpleNamespace())))
        peer.connection.on_close()
        cells = [3300] * 14
        state = dict(t=35, cells_mv=cells)

        def valid(start, status, data, encoding=b''):
            peer.data[:] = b'HTTP/1.0 ' + status + b'\r\n' + encoding + b'\r\n' + data
            with redirect_stdout(io.StringIO()):
                return check(peer, start, state)['valid']

        ok = b'200 OK'
        page = (web.ROOT/'web.html').read_bytes()
        header = b'Content-Encoding: gzip\r\n'
        self.assertTrue(valid(28, ok, gzip.compress(page), header))
        self.assertFalse(valid(28, ok, gzip.compress(page+b'!'), header))
        self.assertTrue(valid(37, b'401 Unauthorized', b''))
        body = json.dumps([50, 46200, 0, 0, 0, 0, 0] + cells).encode()
        self.assertTrue(valid(34, ok, body))
        self.assertFalse(valid(37, b'401 Unauthorized', body))
        self.assertFalse(valid(34, ok, body.replace(b'3300', b'4200')))
