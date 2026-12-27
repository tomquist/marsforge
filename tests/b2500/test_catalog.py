import os
from pathlib import Path
import tempfile
import unittest

from devices.b2500 import build, catalog, matrix, ota, staged, programmer, workshop


class CatalogTests(unittest.TestCase):
    def test_inventory(self):
        self.assertEqual(len(catalog.CATALOG), 99)
        paths = [path for entry in catalog.CATALOG.values() for path in entry['files']]
        self.assertEqual(len(set(paths)), 139)
        for path in paths:
            self.assertFalse(Path(path).is_absolute())
            self.assertNotIn('..', Path(path).parts)
        with self.assertRaises(ValueError):
            catalog.identify(bytes(196608))

    @unittest.skipUnless(os.getenv('B2500_ARCHIVE'), 'requires archive')
    def test_all_images(self):
        root = Path(os.environ['B2500_ARCHIVE'])
        for sha, entry in catalog.CATALOG.items():
            with self.subTest(sha=sha):
                for name in entry['files']:
                    stock = (root/name).read_bytes()
                    self.assertEqual(build.digest(stock), sha)
                self.assertEqual(catalog.identify(stock), entry)
                if entry['layout'] == 'migration':
                    with self.assertRaises(ValueError):
                        build.build(stock, matrix.RECIPE)
                    continue
                image, manifest = build.build(stock, matrix.RECIPE)
                self.assertEqual(len(image), len(stock))
                app = entry['app']
                if app == ota.APP:
                    self.assertIn(build.digest(stock[:ota.HEADER]), ota.LOADERS)
                    self.assertEqual(ota.package(image)[1], image[app:])
                if app == staged.APP:
                    self.assertEqual(build.digest(stock[:staged.HEADER]), staged.LOADER)
                    self.assertLessEqual(len(image), staged.STAGING)
                if app:
                    self.assertEqual(stock[:app-2048], image[:app-2048])
                    self.assertEqual(build.checksum(image, app), image[app-2044:app-2040])
                self.assertIn(b'AT+QBLEADVPARAM=200,200\r\n', image[app:])
                self.assertIn(b'AT+QMTCFG="keepalive",0,45\r\n', image[app:])
                self.assertIn(b'mqtt_keepalive_s', workshop.page(stock))
                http, _ = build.build(stock, {'http_domain': 'battery.test'})
                self.assertIn(b'.battery.test/', http[app:])
                self.assertEqual(len(stock), len(http))
                with tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)/'bundle'
                    build.save(directory, stock, image, manifest)
                    self.assertEqual(build.activate(directory), manifest['sha256'])
                    self.assertEqual(build.activate(directory, rollback=True), sha)

    @unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232')
    def test_balance_guard(self):
        stock = Path(os.environ['B2500_STOCK']).read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/'bundle'
            build.save(directory, stock, *build.build(stock, {'balance_status': True}))
            with self.assertRaisesRegex(ValueError, 'balance_status'):
                programmer.prepare(directory, stock + bytes(65536))
