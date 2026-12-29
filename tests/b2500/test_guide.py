"""Exercise the same feature combinations through the CLI and the local forms."""
from contextlib import redirect_stdout
from html.parser import HTMLParser
import http.client
from io import BytesIO, StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from zipfile import ZipFile

from devices.b2500 import build, guide, workshop
from devices.b2500.__main__ import main


class Form(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.values = {}
        self.feed(body.decode())

    def handle_starttag(self, tag, attrs):
        row = dict(attrs)
        if tag == 'input' and (row['type'] != 'checkbox' or 'checked' in row):
            self.values[row['name']] = row.get('value', 'on')


@unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both stock files')
class Guide(unittest.TestCase):
    def setUp(self):
        self.early = Path(os.environ['B2500_V230']).read_bytes()
        self.stock = Path(os.environ['B2500_STOCK']).read_bytes()

    def test_pairs(self):
        for stock in (self.early, self.stock):
            name, groups = guide.catalogue(stock)
            features = [key for group in groups.values() for key in group]
            for count in (1, 2):
                for keys in combinations(features, count):
                    with self.subTest(version=name, features=keys):
                        resolved, options = guide.resolve(groups, keys, {})
                        self.assertTrue(set(keys) <= resolved.keys())
                        for feature in resolved.values():
                            self.assertTrue(set(feature.needs) <= resolved.keys())
                        self.assertEqual(len(build.build(stock, options)[0]), len(stock))

    def test_dependencies(self):
        for stock in (self.early, self.stock):
            opts = workshop.selection(stock, 'use_discovery=on&use_bluetooth=on')[3]
            self.assertTrue(opts['local_json'])
            self.assertNotIn('mqtt_controls', opts)
            self.assertEqual(opts['ble_advertising_units'], 200)
            grid = workshop.selection(stock, 'use_grid=on')[3]
            self.assertEqual(grid.get('mqtt_controls', False), stock == self.early)
            for form in ('', 'use_live=off', 'use_controls=on&http_domain=lab.test',
                         'use_grid=on&grid_import_w=300', 'use_grid=on&use_grid=on',
                         'use_grid=on&balance_status=on', 'use_unknown=on'):
                with self.assertRaises(ValueError):
                    workshop.review(stock, form)
        with self.assertRaises(ValueError):
            workshop.review(self.early, 'use_schedule=on')
        self.assertNotIn(b'name=use_schedule', workshop.page(self.early))
        self.assertIn(b'name=use_schedule', workshop.page(self.stock))
        self.assertNotIn('grid_import_w', workshop.selection(self.stock, 'use_details=on')[3])
        self.assertNotIn('default_schedule_w', workshop.selection(self.stock, 'use_live=on')[3])

    def test_schedule_only(self):
        options = workshop.selection(self.stock, 'use_schedule=on&default_schedule_w=150')[3]
        self.assertEqual(options, {'default_schedule_w': 150})
        image, manifest = build.build(self.stock, options)
        self.assertEqual([x['offset'] for x in manifest['edits']], ['0x1645e'])
        self.assertEqual(image[0x1645e:0x16462], bytes([79, 240, 150, 1]))
        for watts in [True, 49, 256]:
            with self.assertRaises(ValueError):
                build.build(self.stock, {'default_schedule_w': watts})

    def test_http_and_cli(self):
        try:
            server = workshop.server(self.stock, 0)
        except PermissionError:
            self.skipTest('loopback disabled')
        with server, tempfile.TemporaryDirectory() as tmp:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            self.addCleanup(thread.join)
            client = http.client.HTTPConnection(*server.server_address)

            def submit(path, fields, status=200):
                client.request('POST', path, urlencode(fields), headers={
                    'Content-Type': 'application/x-www-form-urlencoded',
                    'Origin': f'http://127.0.0.1:{server.server_port}'})
                response = client.getresponse()
                self.assertEqual(response.status, status)
                return response.read()

            try:
                client.request('GET', '/')
                fields = Form(client.getresponse().read()).values
                fields.update(use_discovery='on', use_schedule='on', default_schedule_w='150')
                bad = submit('/review', dict(fields, http_domain='<script>'), 400)
                self.assertNotIn(b'<script>', bad)
                self.assertEqual(Form(bad).values['default_schedule_w'], '150')
                review = submit('/review', fields)
                self.assertIn(b'Required by your choices', review)
                self.assertNotIn(b'Change battery settings', review)
                hidden = Form(review).values
                self.assertEqual(Form(submit('/edit', hidden)).values, fields)
                submit('/download', dict(hidden, default_schedule_w='999'), 400)
                data = submit('/download', hidden)
            finally:
                client.close()
                server.shutdown()
            folder = Path(tmp)/'trial'
            args = ['compose', os.environ['B2500_STOCK'], 'discovery', 'schedule',
                    '--set', 'default_schedule_w=150']
            with redirect_stdout(StringIO()):
                main(args)
                self.assertFalse(folder.exists())
                main(args + ['--output', str(folder)])
            with ZipFile(BytesIO(data)) as z:
                self.assertEqual(z.read('patched.bin'), build.check(folder)[1])
                self.assertEqual(json.loads(z.read('recipe.json')), build.read_json(folder/'recipe.json'))

    def test_saved_examples(self):
        for stock in (self.early, self.stock):
            for name in build.inspect(stock)['recipes']:
                with ZipFile(BytesIO(workshop.bundle(stock, 'example='+Path(name).stem))) as z:
                    self.assertEqual(json.loads(z.read('recipe.json')), workshop.preset_options(Path(name).stem))
        for form in ('example=portable&preset=adaptive', 'example=../portable', 'example=lab&mqtt_port=80'):
            with self.assertRaises(ValueError):
                workshop.bundle(self.stock, form)
