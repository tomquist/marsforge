import http.client
from io import BytesIO
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from zipfile import ZipFile

from devices.b2500 import build, workshop


RECIPES = Path(__file__).parents[2] / 'recipes/b2500'


@unittest.skipUnless(os.getenv('B2500_V230'), 'set B2500_V230')
class V230Tests(unittest.TestCase):
    def test_v230(self):
        image = Path(os.environ['B2500_V230']).read_bytes()
        patched, manifest = build.build(image, build.read_json(RECIPES / 'lab.json'))
        self.assertEqual(manifest['profile'], 'HMA-1 V230')
        self.assertEqual(build.digest(patched), '6849194270550afc128caf496a8e881e671bd1a62eeaeaaae1e96fefcc731b58')
        self.assertNotIn(b'name=use_heatsink', workshop.page(image))
        self.assertIn(b'h1=%d,h2=%d,h3=%d', build.build(image, {'fix_duplicate_h2': True})[0])
        for option in ({'heatsink_adc': True}, {'private_clock': True}, {'http_timeout_s': 15}):
            with self.assertRaises(ValueError):
                build.build(image, option)


@unittest.skipUnless(os.getenv('B2500_STOCK'), 'set B2500_STOCK')
class ExtendedTests(unittest.TestCase):
    def setUp(self):
        self.stock = Path(os.environ['B2500_STOCK']).read_bytes()
        self.recipe = build.read_json(RECIPES / 'extended.json')
        self.form = urlencode({k: 'on' if v is True else v for k,v in self.recipe.items()})

    def test_extended(self):
        image, manifest = build.build(self.stock, self.recipe)
        self.assertEqual(manifest['sha256'], '76023b271fc797eff4d0b34906d1ab621fc27390262e1d88ebae856b684f1f4b')
        self.assertEqual(image[0x7004:0x7008], build.checksum(image))
        self.assertEqual(image[:0x7000], self.stock[:0x7000])
        self.assertIn(b',ntc1=%d,ntc2=%d\0', image)
        self.assertNotIn(b'h1=%d,h2=%d,h2=%d', image)
        self.assertNotIn(b'?uid=', image)
        for key in ('heatsink_adc', 'fix_duplicate_h2'):
            with self.assertRaises(ValueError):
                build.build(self.stock, {key: 1})

    def test_balance_option(self):
        self.assertIn(b'name=use_balance', workshop.page(self.stock))
        with ZipFile(BytesIO(workshop.bundle(self.stock, 'balance_status=on'))) as z:
            expected, _ = build.build(self.stock, {'balance_status': True})
            self.assertEqual(z.read('patched.bin'), expected)

    def test_form(self):
        with ZipFile(BytesIO(workshop.bundle(self.stock, self.form))) as z, tempfile.TemporaryDirectory() as d:
            z.extractall(d)
            self.assertEqual(build.read_json(Path(d)/'recipe.json'), self.recipe)
            self.assertEqual(build.check(Path(d))[0], self.stock)
        for body in ('mqtt_host=x&mqtt_host=y', 'private_clock=no', 'mqtt_port=5', 'file=anything'):
            with self.assertRaises(ValueError):
                workshop.bundle(self.stock, body)

    def test_http(self):
        try:
            server = workshop.server(self.stock, 0)
        except PermissionError:
            self.skipTest('loopback disabled')
        with server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                client = http.client.HTTPConnection(*server.server_address, timeout=5)
                client.request('GET', '/')
                self.assertIn(b'name=use_heatsink', client.getresponse().read())
                for origin, expected in [('https://example.com', 403),
                                         (f'http://127.0.0.1:{server.server_port}', 200)]:
                    client.request('POST','/build',self.form, headers={
                        'Content-Type':'application/x-www-form-urlencoded', 'Origin':origin})
                    response = client.getresponse()
                    self.assertEqual(response.status, expected)
                    data = response.read()
                    if expected == 200:
                        with ZipFile(BytesIO(data)) as archive:
                            self.assertEqual(archive.read('patched.bin'), build.build(self.stock,self.recipe)[0])
                client.close()
            finally:
                server.shutdown()
                thread.join()


@unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both firmware images required')
class InstallTests(unittest.TestCase):
    def test_both_images(self):
        from devices.b2500 import programmer
        from .test_build import replay
        for key, recipe in [('B2500_V230','lab.json'), ('B2500_STOCK','extended.json')]:
            with self.subTest(key=key), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / 'test'
                stock = Path(os.environ[key]).read_bytes()
                candidate, manifest = build.build(stock, build.read_json(RECIPES / recipe))
                build.save(folder, stock, candidate, manifest)
                with self.assertRaises(ValueError):
                    build.activate(folder, expected='mismatched hash')
                self.assertFalse((folder/'active.bin').exists())
                build.activate(folder, expected=manifest['sha256'])
                self.assertEqual((folder/'active.bin').read_bytes(), candidate)
                backup = stock + bytes(range(256)) * 256
                expected, pages = programmer.prepare(folder, backup)
                actual = replay(backup, programmer.hex_image(candidate, pages))
                self.assertEqual(actual, expected)
                self.assertEqual(replay(actual, programmer.hex_image(backup, pages)), backup)
                build.activate(folder, rollback=True)
                self.assertEqual((folder/'active.bin').read_bytes(), stock)
