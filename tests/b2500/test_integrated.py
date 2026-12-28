"""Reproduce the two emulator-only combined builds without distributing images."""
from contextlib import redirect_stdout, redirect_stderr
import gzip
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from devices.b2500 import integrated as m, ota, compact
from devices.b2500.__main__ import main
from devices.b2500.build import checksum, digest
from devices.b2500.profile.targets import BASIC, LOCAL

ROOT = Path(__file__).resolve().parents[2]
RECIPE = ROOT/'recipes/b2500/adaptive.json'


class Combined(unittest.TestCase):
    def test_page(self):
        html = m.page()
        self.assertIn(b"method:path?'POST':'GET'",html)
        self.assertIn(b"confirm(",html)
        self.assertIn(b"if(k==3)n=1-n",html)
        self.assertNotIn(b'/* measurements */',html)
        self.assertNotIn(b'http://',html)
        self.assertLessEqual(len(gzip.compress(html)),3700)

    def test_restore_covers_all_extension_pages(self):
        stock = bytes(m.BASE)
        restore = m.transfer_image(stock)
        self.assertEqual(len(restore), m.LIMIT)
        self.assertEqual(restore[m.BASE:], b'\xff' * (m.LIMIT-m.BASE))
        self.assertEqual(restore[ota.APP:m.BASE], stock[ota.APP:])
        header, app = ota.package(restore, extended=True)
        self.assertEqual(int.from_bytes(header[:4], 'little'), len(app))
        self.assertEqual(header[4:], checksum(restore))
        with self.assertRaises(ValueError):
            ota.package(restore)
        for malformed in (restore[:m.BASE], restore[:-1], restore[:-1]+b'\0'):
            with self.assertRaises(ValueError):
                ota.package(malformed, extended=True)
        with self.assertRaises(ValueError):
            m.transfer_image(restore+b'\xff')

    def test_unknown(self):
        with self.assertRaisesRegex(ValueError, 'exact'):
            m.build(bytes(m.BASE),b'',radio='202512040635',activation=b'',token=b'',options={})

    @unittest.skipUnless(shutil.which('arm-none-eabi-gcc'), 'requires ARM toolchain')
    def test_build(self):
        for env,target in [('B2500_V230',BASIC),('B2500_STOCK',LOCAL)]:
            if not (os.getenv(env) and os.getenv('FC41D_TARGET')):
                self.skipTest('requires both stocks and FC41D_TARGET')
            stock = Path(os.environ[env]).read_bytes()
            token = bytes(range(16))
            activation = bytes(range(16,32))
            with self.assertRaisesRegex(ValueError, 'separate'):
                m.build(stock,b'',radio='202512040635',activation=token,token=token,options={})
            with tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp)
                key, ble, out = (folder/name for name in ['web.mfkey','ble.mfkey','image.bin'])
                key.write_text(token.hex())
                ble.write_bytes(activation)
                args = ['integrated-emu',os.environ[env],str(RECIPE),os.environ['FC41D_TARGET'],
                        str(out),'--key',str(key),'--activation-file',str(ble),
                        '--starting-radio','202512040635']
                with redirect_stdout(io.StringIO()) as capture:
                    main(args)
                image = out.read_bytes()
                report = json.loads(capture.getvalue())
                self.assertEqual(out.stat().st_mode & 0o777,0o600)
                self.assertEqual(report['stock_sha256'],target.sha256)
                self.assertEqual(report['sha256'],digest(image))
                self.assertEqual(image[:0x7000],stock[:0x7000])
                self.assertEqual(image[0x7004:0x7008],checksum(image))
                self.assertEqual(report['loader_sha256'], digest(stock[:ota.HEADER]))
                with self.assertRaisesRegex(ValueError, 'bootloader'):
                    m.simulate_ota(stock, bytes([image[0]^1])+image[1:])
                with self.assertRaisesRegex(ValueError, 'size'):
                    m.simulate_ota(stock, image[:-1])
                self.assertEqual(len(image),len(stock))
                self.assertEqual(len(image),report['transfer_bytes'])
                self.assertEqual(ota.package(image)[1], image[ota.APP:])
                self.assertEqual(image[ota.HEADER:ota.HEADER+4],stock[ota.HEADER:ota.HEADER+4])
                self.assertEqual(report['extension_bytes'], 0)
                self.assertLessEqual(report['payload_bytes'],report['reclaimed_bytes'])
                compressed = gzip.compress(m.page(), compresslevel=9, mtime=0)
                self.assertEqual(len(compressed),report['html_gzip'])
                self.assertIn(compressed[:m.PAGE_SPLIT], image[ota.APP:])
                self.assertIn(compressed[m.PAGE_SPLIT:], image[ota.APP:])
                adaptive, _ = m.firmware.build(stock, report['options'])
                slots, redirects = compact.layout(adaptive, target)
                self.assertEqual(sum(n for _,n in slots),report['reclaimed_bytes'])
                self.assertFalse(report['requires_loader_match'])
                self.assertEqual(len(redirects),12)
                # Changes are confined to the HTTP state table and 11
                # application model pointers. Retain the stock routines.
                table,old,new = redirects[0]
                self.assertEqual(new, old[:3]+old[-1:]*9)
                self.assertEqual(len(new),12)
                for at,old,new in redirects[1:]:
                    dest = int.from_bytes(new,'little') - compact.FLASH
                    source = int.from_bytes(old,'little') - compact.FLASH
                    self.assertTrue(ota.APP <= dest < m.BASE)
                    size = 24 if adaptive[source:source+2]==b'eu' else 912
                    self.assertEqual(image[dest:dest+size], adaptive[source:source+size])
                starts = ((0x1222c, 0x12730, 0x1f33c, 0x26870) if target is BASIC else
                          (0x1243c, 0x12940, 0x1f6a4, 0x26c64))
                for start,n in zip(starts,(350,294,396,1122)):
                    self.assertEqual(image[start:start+n], adaptive[start:start+n])
                # Erasing the source loader cannot change allocation or
                # redirection choices for the application.
                self.assertEqual(compact.layout(bytes(ota.APP)+adaptive[ota.APP:], target),
                                 (slots, redirects))
                for at,old,new in redirects:
                    self.assertEqual(adaptive[at:at+len(old)],old)
                    self.assertEqual(image[at:at+len(new)],new)
                for at in (slots[0][0], slots[4][0], redirects[-1][0], slots[-1][0]):
                    damaged = bytearray(adaptive)
                    damaged[at] ^= 1
                    with self.assertRaises(ValueError):
                        compact.layout(damaged,target)
                for secret in [token.hex(),activation.hex().upper()]:
                    self.assertIn(secret.encode(),image[ota.APP:])
                    self.assertNotIn(secret,capture.getvalue())
                    self.assertNotIn(secret.encode(),m.page())
                with redirect_stderr(io.StringIO()),self.assertRaises(SystemExit):
                    main(args)


class IntegratedEvidence(unittest.TestCase):
    """Check capture integrity. A review result is never a hardware release."""

    def check_version(self, version, target):
        def read(name):
            path = ROOT/'verification/b2500/integrated'/f'{version}-{name}.json'
            return json.loads(path.read_text())

        build = read('build')
        self.assertEqual(build['stock_sha256'], target.sha256)
        self.assertEqual(build['options'], json.loads(RECIPE.read_text()))
        self.assertEqual(build['extension_bytes'], 0)
        self.assertFalse(build['requires_loader_match'])
        self.assertEqual(len(bytes.fromhex(build['loader_sha256'])), 32)
        self.assertLessEqual(build['payload_bytes'],build['reclaimed_bytes'])
        self.assertEqual(build['transfer_bytes'], m.BASE)
        ble = read('ble')
        other = LOCAL if target is BASIC else BASIC
        for name, resident in [('ota', target), ('cross', other)]:
            cycle = read(name)
            self.assertEqual(cycle['marsemu'], ble['marsemu'])
            self.assertEqual(cycle['erased_bytes'], 0)
            self.assertEqual(cycle['restore']['target_file'], resident.sha256)
            self.assertEqual(cycle['restored_sha256'], resident.sha256)
            self.assertEqual(cycle['install']['target_file'], build['sha256'])
            self.assertEqual(cycle['install']['input_sha256'], resident.sha256)
            self.assertEqual(cycle['restore']['input_sha256'], cycle['install']['flash_sha256'])
            for leg in ('install', 'restore'):
                trace = cycle[leg]
                self.assertTrue(trace['strict'] and trace['reset'] and trace['pending_cleared'])
                self.assertTrue(trace['bootloader_and_header_preserved'])
                self.assertFalse(trace['violations'])
                self.assertEqual(trace['pages_read_back']*ota.PAGE, m.BASE-ota.APP)
                self.assertEqual(trace['blocks_acknowledged']*ota.BLOCK, m.BASE-ota.APP)
        self.assertEqual(read('cross')['install']['flash_sha256'],
                         read('swapped')['candidate']['install']['flash_sha256'])
        self.assertEqual(ble['mcu_sha256'], build['sha256'])
        self.assertEqual(ble['ota_sha256'], build['ota_sha256'])
        self.assertTrue(ble['installed'] and ble['strict'])
        self.assertFalse(ble['resets'] or ble['bad_crc'] or ble['trips'])
        self.assertEqual(ble['blocks'], (ble['bytes']+1535)//1536)
        names = [name for time, name in ble['advertisements']]
        self.assertEqual(names[0], names[-1])
        self.assertEqual(names[1], 'MF_B2500')
        self.assertTrue(all(ble['info_sizes']))

        for test in ('faults', 'radio', 'radio-2024'):
            report = read(test)
            a, b = report['stock'], report['candidate']
            self.assertEqual(a['image'], target.sha256)
            self.assertEqual(b['image'], build['sha256'])
            self.assertTrue(a['strict'] and b['strict'])
            self.assertFalse(b['fault'] or b['resets'] or b['halted'])
            self.assertTrue(b['code_intact'])
            self.assertFalse(any(z['kind']=='uart' for z in b['diagnostics']))
            self.assertEqual(report['integrations']['differences'], {})
            self.assertEqual(report['integrations']['pairs'], 10*report['seconds'])
            self.assertEqual(report['status'], 'review' if report['issues'] else 'pass')
            allowed = {'candidate missing or mistimed plant ticks',
                       'stock missing or mistimed plant ticks'}
            if test != 'faults':
                allowed.add('ac_w')
                self.assertLessEqual(report['comparison']['peaks']['ac_w'], 24)
            if test == 'radio-2024':
                allowed.add('stock UART diagnostics')
            self.assertLessEqual(set(report['issues']), allowed)
            if test == 'faults':
                self.assertEqual(report['marsemu'], ble['marsemu'])
                self.assertEqual(len(b['replies']), 6)
                self.assertTrue(report['pins']['PB14']['sequence_match'])
                self.assertEqual(report['pins']['PB14']['candidate'], 15)
                self.assertEqual(report['comparison']['trip_edges']['stock'],
                                 report['comparison']['trip_edges']['candidate'])
                self.assertTrue(report['pins']['PB14']['within'])
                self.assertLessEqual(report['pins']['PB14']['peak_s'], 0.1)
                continue
            self.assertEqual(b['radio'], ble['radio_sha256' if test=='radio' else 'ota_sha256'])
            self.assertEqual(b['marsemu'], ble['marsemu'])
            self.assertEqual([x['status'] for x in b['requests'] if x['valid']],
                             [200,200,401,200,200,200])
            self.assertEqual(b['requests'][0]['body_sha256'], digest(m.page()))
            control = report['controls']
            self.assertEqual(set(map(int,control['configs'])), set(range(52)))
            actions = control['actions']
            self.assertEqual([x['status'] for x in actions[1:4]], [401,400,400])
            self.assertEqual(actions[0]['settings'], actions[4]['settings'])
            self.assertEqual(actions[0]['settings'], actions[-1]['settings'])
            self.assertIn(actions[9]['settings'], control['states'])
            self.assertEqual({x['path'].split('/')[2] for x in actions[5:10]
                              if x['status']==200}, set('01234'))
            self.assertEqual(control['retries'], [])
            self.assertEqual(control['issues'], [])
            self.assertNotIn('meter cadence regression', report['issues'])
            self.assertFalse(any(z['kind']=='uart' for z in control['health']['diagnostics']))

        if version == '230':
            idle = read('idle-2024')
            self.assertEqual(idle['stock']['image'], target.sha256)
            self.assertEqual(idle['candidate']['image'], build['sha256'])
            self.assertEqual(idle['integrations']['differences'], {})
            self.assertEqual(idle['integrations']['pairs'], 520)

        before, after = read('stock-meter'), read('meter')
        self.assertEqual(before['image'], target.sha256)
        self.assertEqual(after['image'], build['sha256'])
        self.assertEqual(after['revision'], ble['marsemu'])
        for key in ('uid','seed','scenario','revision'):
            self.assertEqual(before[key],after[key])
        self.assertTrue(before['strict'] and after['strict'])
        self.assertFalse(after['resets'] or after['fault'] or after['balance_writes'])
        self.assertEqual(after['readback'][-1][1:], ['1','3'])
        self.assertEqual(len(after['configs']), 52)
        self.assertLessEqual(abs(after['samples'][-1]['grid_w']-build['options']['grid_import_w']),5)

    def test_v230(self):
        self.check_version('230', BASIC)

    def test_v232(self):
        self.check_version('232', LOCAL)
