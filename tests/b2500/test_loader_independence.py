"""Opt-in strict tests of the integrated application with a different resident loader.

Run with B2500_V230, B2500_STOCK, B2500_INTEGRATED_230 and B2500_INTEGRATED_232
set to the two stock and two compact image paths. Only emulated flash is used.
"""
from pathlib import Path
import json
import os
from struct import unpack_from
import unittest

from devices.b2500 import differential, loader_check, ota
from devices.b2500.profile.targets import BASIC, LOCAL
from core.bundles import digest


def loader_references(stock, image):
    """Look for newly introduced absolute flash pointers and direct branches.

    This conservative scan includes literal pools and other data. It cannot
    detect a dynamically calculated address, so we also trace executed code
    and data reads on the MCU.
    """
    refs = []
    for site in range(ota.APP, len(image)-3, 2):
        if image[site:site+4] == stock[site:site+4]:
            continue
        hi, lo = unpack_from('<HH', image, site)
        if lo == 0x0800 and hi < ota.HEADER:
            refs.append((hex(site), 'pointer', hex(hi)))
        # Every Thumb BL/B.W to the loader here has displacement < 192 KiB
        # and both J bits set. Reconstruct the signed immediate in bytes.
        if hi & 0xf800 == 0xf000 and lo & 0xf800 in (0xb800, 0xf800):
            delta = ((hi & 0x7ff) << 12) | ((lo & 0x7ff) << 1)
            if delta & 0x400000:
                delta -= 0x800000
            dest = site + 4 + delta
            if 0 <= dest < ota.HEADER:
                refs.append((hex(site), 'branch', hex(dest)))
    return refs


def exercise(package, resident):
    """Boot the application with the other stock loader, tracing CPU accesses."""
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.module import Fc41dConfig
    from marsemu.fc41d.net import Network

    _, app = ota.package(package)
    ota.package(resident)
    image, transfer = ota._simulate('install', resident, package, strict=True)
    if image[:ota.APP] != resident[:ota.APP] or image[ota.APP:len(package)] != app:
        raise AssertionError('cross-loader readback failed')
    device = B2500(image, pv=[300, 300], control_kwargs=dict(
        profile='b2500-v3', strict=True, uid=bytes(range(12)),
        network=Network(http='offline', mqtt='offline', sockets='offline'),
        fc41d=Fc41dConfig(wifi_provisioned=False)))
    control = device.control
    cpu = control.machine
    entered, replies = [], []
    hits = {}

    def fetch(machine):
        if entered:
            hits.setdefault('execute', hex(machine.pc))

    def memory(event):
        if entered:
            hits.setdefault(event.kind, (hex(event.pc), hex(event.addr)))

    try:
        # The resident loader runs normally. Arm access accounting when the
        # application's actual reset handler executes, not on a timer.
        entry = int.from_bytes(app[4:8], 'little') & ~1
        cpu.add_code_hook(entry, lambda m: entered.append(m.reset_count))
        for base in (cpu.flash_base, 0):
            cpu.add_code_hook(base, fetch, end=base + ota.HEADER - 1)
            cpu.add_mem_hook(base, memory, size=ota.HEADER, on='rw')
        connect_house(device, House({'A': 400}))
        control.on('ble_notify', lambda uuid, payload: replies.append((uuid, bytes(payload))))
        device.run(35, until=lambda: control.fc41d.ble_adv or bool(hits))
        if hits:
            raise AssertionError(f'loader access after application entry: {hits}')
        if not control.fc41d.ble_adv:
            raise AssertionError('no application advertisement')
        device.run(2.4)
        control.ble_connect()
        device.run(1)
        control.ble_write(loader_check.INFO)
        device.run(4, until=lambda: any(p[2:4] == loader_check.INFO[2:4] for _, p in replies))
        info = [loader_check.parse_info(p) for u, p in replies
                if u == 'ff02' and p[2:4] == loader_check.INFO[2:4]]
        return dict(image=digest(package), resident=digest(resident[:ota.HEADER]),
                    marsemu=differential.revision(), install=transfer,
                    info=[list(row) for row in info], entries=entered, loader_access=hits, strict=cpu.strict,
                    code_intact=cpu.flash_bytes()[:len(package)] == image[:len(package)],
                    resets=cpu.reset_count-1, halted=device.status()['halted'], fault=cpu.fault,
                    issues=[v for v in cpu.violations() if not v.get('note') or v['kind']=='uart'])
    finally:
        device.close()


class LoaderIndependence(unittest.TestCase):
    def test_scanner(self):
        from devices.b2500.balance import _call
        site = ota.APP + 4
        old = bytes(site + 12)
        changed = bytearray(old)
        changed[site:site+4] = _call(site, 0x2010)
        changed[site+4:site+8] = (0x08003410).to_bytes(4, 'little')
        changed[site+8:] = _call(site+8, 0x7800)
        self.assertEqual(loader_references(old, changed), [
            (hex(site), 'branch', '0x2010'), (hex(site+4), 'pointer', '0x3410')])
        self.assertFalse(loader_references(changed, changed))

    def check_run(self, result, version, loader, package_hash, resident_hash):
        self.assertEqual(result['image'], package_hash)
        trace = result['install']
        self.assertEqual(trace['input_sha256'], resident_hash)
        self.assertEqual(trace['target_file'], package_hash)
        self.assertTrue(trace['strict'] and trace['bootloader_and_header_preserved'])
        self.assertTrue(trace['pending_cleared'] and trace['reset'])
        self.assertEqual(trace['pages_read_back']*ota.PAGE, 0x30000-ota.APP)
        self.assertEqual(trace['blocks_acknowledged']*ota.BLOCK, 0x30000-ota.APP)
        self.assertFalse(trace['violations'])
        self.assertTrue(result['strict'] and result['code_intact'])
        self.assertEqual(result['entries'], [1])
        self.assertFalse(result['fault'] or result['resets'] or result['halted'])
        self.assertFalse(result['loader_access'] or result['issues'], result)
        self.assertEqual(result['info'], [[version, loader]])

    @unittest.skipUnless(all(os.getenv(key) for key in
                             ('B2500_V230', 'B2500_STOCK', 'B2500_INTEGRATED_230', 'B2500_INTEGRATED_232')),
                         'opt-in stock and compact images required')
    def test_swapped_loaders(self):
        a = Path(os.environ['B2500_V230']).read_bytes()
        b = Path(os.environ['B2500_STOCK']).read_bytes()
        self.assertEqual(digest(a), BASIC.sha256)
        self.assertEqual(digest(b), LOCAL.sha256)
        for version, stock, other, loader in [('230.7', a, b, 108), ('232.2', b, a, 107)]:
            candidate = Path(os.environ['B2500_INTEGRATED_'+version[:3]]).read_bytes()
            self.assertEqual(candidate[:ota.HEADER], stock[:ota.HEADER])
            self.assertNotEqual(candidate[ota.APP:], stock[ota.APP:])
            self.assertEqual(len(candidate), len(stock))
            pair = {'new_loader_references': loader_references(stock, candidate)}
            self.assertEqual(pair['new_loader_references'], [])
            for title, image in [('stock', stock), ('candidate', candidate)]:
                with self.subTest(version=version, image=title):
                    result = exercise(image, other)
                    self.check_run(result, version, loader, digest(image), digest(other))
                    self.assertEqual(result['resident'], digest(other[:ota.HEADER]))
                    pair[title] = result
            print(json.dumps(pair), flush=True)

    def test_recorded_loader_access(self):
        folder = Path(__file__).resolve().parents[2]/'verification/b2500/integrated'

        def read(name):
            return json.loads((folder/(name+'.json')).read_text())

        for version, resident, loader in [('230.7', '232', 108), ('232.2', '230', 107)]:
            with self.subTest(version=version):
                app = version[:3]
                pair = read(app+'-swapped')
                build, other = read(app+'-build'), read(resident+'-build')
                self.assertEqual(pair['new_loader_references'], [])
                for role, key in [('stock', 'stock_sha256'), ('candidate', 'sha256')]:
                    result = pair[role]
                    self.assertEqual(result['resident'], other['loader_sha256'])
                    self.assertEqual(result['marsemu'], read(app+'-ota')['marsemu'])
                    self.check_run(result, version, loader, build[key], other['stock_sha256'])
