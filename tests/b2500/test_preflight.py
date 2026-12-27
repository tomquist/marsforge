"""Rehearsal gates and failure paths. No hardware connections."""
from pathlib import Path
import json
import os
import tempfile
import unittest

from devices.b2500 import build, catalog, matrix, ota, preflight as pf, programmer

RECORDS = Path(__file__).parents[2] / 'verification/b2500' / 'v4'


class Gates(unittest.TestCase):
    def test_risk(self):
        self.assertEqual(pf.classify(matrix.RECIPE), 'literal')
        self.assertEqual(pf.classify({'private_clock': True}), 'communications')
        self.assertEqual(pf.classify({'mqtt_host': 'example.org'}), 'native_code')
        self.assertEqual(pf.classify({'balance_status': True, 'mqtt_host': 'example.org'}), 'emulator_only')
        for options in ({}, {'new_patch': True}):
            with self.assertRaises(ValueError):
                pf.classify(options)

    def test_hex_decoder(self):
        image = bytes(range(256))*1024
        pages = [0x7000, 0x10000]
        raw = programmer.hex_image(image, pages).encode()
        self.assertEqual(pf._decode_hex(raw, image, pages)[pages[1]], image[0x10000:0x10800])
        lines = raw.splitlines(keepends=True)
        for invalid in [lines[:-1], lines[:1] + lines[2:], lines[:2] + lines[1:],
                        lines[:1] + [lines[2], lines[1]] + lines[3:],
                        [programmer.record(4, 0, bytes(2)).encode()] + lines[1:]]:
            with self.assertRaises(ValueError):
                pf._decode_hex(b''.join(invalid), image, pages)
        with self.assertRaises(ValueError):
            pf._decode_hex(raw, bytes(len(image)), pages)

    def test_catalog_records(self):
        data = json.loads((RECORDS/'preflight-catalog.json').read_text())
        self.assertEqual(data['recipe'], matrix.RECIPE)
        self.assertEqual(data['physical_install'], 'blocked')
        rows = data['reports']
        self.assertCountEqual([row['stock_sha256'] for row in rows], catalog.CATALOG.keys())
        for row in rows:
            entry = catalog.CATALOG[row['stock_sha256']]
            if entry['layout'] == 'migration':
                self.assertEqual(row['status'], 'migration_excluded')
                continue
            self.assertEqual(row['status'], 'bundle_checked')
            checks = row['checks']
            self.assertTrue(checks['vector_check'])
            self.assertEqual(int(checks['app_offset'], 16), entry['app'])
            self.assertIs(checks['checksum_check'], True if entry['app'] else None)

    def test_fixture_records(self):
        for version in ('v230', 'v232'):
            record = json.loads((RECORDS/f'preflight-{version}.json').read_text())
            self.assertIn('Marsemu', record['fixture'])
            self.assertEqual(record['physical_install'], 'blocked')
            self.assertEqual(record['file_rehearsal']['covered_file_boundaries'],
                             len(record['image_checks']['changed_page_offsets'])*258)
            self.assertIsNone(record['file_rehearsal']['restore_readback'])


@unittest.skipUnless(os.getenv('B2500_STOCK'), 'requires V232')
class RealBundle(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.bundle = self.root/'bundle'
        self.stock = Path(os.environ['B2500_STOCK']).read_bytes()
        self.image, self.manifest = build.build(self.stock, matrix.RECIPE)
        build.save(self.bundle, self.stock, self.image, self.manifest)
        self.backup = self.stock + bytes(programmer.FLASH - len(self.stock))
        self.files = [self.root/'first', self.root/'second']
        for path in self.files:
            path.write_bytes(self.backup)

    def test_recovery_artifacts(self):
        first = pf.audit(self.bundle)
        self.assertIsNone(first['file_rehearsal'])
        self.assertEqual(first['physical_install'], 'blocked')
        after, pages = programmer.prepare(self.bundle, self.backup)
        for name, target in [('install', after), ('restore', self.backup)]:
            (self.root/(name+'.hex')).write_text(programmer.hex_image(target, pages))
            (self.root/name).write_bytes(target)
        kwargs = dict(backups=self.files, pages=self.root, installed=self.root/'install', restored=self.root/'restore')
        result = pf.audit(self.bundle, **kwargs)
        self.assertEqual(result['physical_install'], 'blocked')
        self.assertTrue(result['file_rehearsal']['restore_readback'])
        self.assertEqual(result['file_rehearsal']['covered_file_boundaries'], 258*len(pages))
        (self.root/'restore').write_bytes(self.backup[:-1]+b'X')
        with self.assertRaisesRegex(ValueError, 'restore readback'):
            pf.audit(self.bundle, **kwargs)
        (self.root/'restore').write_bytes(self.backup)
        (self.root/'restore.hex').write_text(programmer.hex_image(after, pages))
        with self.assertRaisesRegex(ValueError, 'HEX data mismatch'):
            pf.audit(self.bundle, **kwargs)

    def test_mismatch_and_pending(self):
        for paths in [[self.files[0]]*2, self.files[:1]]:
            with self.assertRaises(ValueError):
                pf.audit(self.bundle, backups=paths)
        self.files[1].write_bytes(self.backup[:-1]+b'X')
        with self.assertRaisesRegex(ValueError, 'backup mismatch'):
            pf.audit(self.bundle, backups=self.files)
        record = bytearray(self.backup)
        record[ota.RECORD+16] = 2
        for path in self.files:
            path.write_bytes(record)
        with self.assertRaisesRegex(ValueError, 'pending'):
            pf.audit(self.bundle, backups=self.files)
        record[33] ^= 1
        for path in self.files:
            path.write_bytes(record)
        with self.assertRaisesRegex(ValueError, 'stock'):
            pf.audit(self.bundle, backups=self.files)

    def test_experimental_guard(self):
        bundle = self.root/'balance'
        build.save(bundle, self.stock, *build.build(self.stock, {'balance_status': True}))
        self.assertFalse(pf.audit(bundle)['programmer_file_review_supported'])
        with self.assertRaisesRegex(ValueError, 'no programmer'):
            pf.audit(bundle, backups=self.files)

    def test_stale_and_modified(self):
        active = self.bundle/'active.bin'
        active.write_bytes(b'unknown')
        with self.assertRaisesRegex(ValueError, 'active image'):
            pf.audit(self.bundle)
        active.write_bytes(self.image)
        manifest = self.bundle/'manifest.json'
        manifest.write_text('{"options": {}, "options": {}}')
        with self.assertRaisesRegex(ValueError, 'manifest'):
            pf.audit(self.bundle)
        manifest.write_text(json.dumps(self.manifest))
        (self.bundle/'patched.bin').write_bytes(self.image[:-1])
        with self.assertRaisesRegex(ValueError, 'reproducible'):
            pf.audit(self.bundle)
