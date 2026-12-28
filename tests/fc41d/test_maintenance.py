"""Normal BLE, on-demand entry, and automatic recovery on a real firmware pair."""
import os
from pathlib import Path
import unittest

from devices.b2500.relay import build, trigger
from devices.fc41d.native import chain


@unittest.skipUnless(os.getenv('FC41D_RECOVERY'), 'opt-in dual processor recovery runs')
class Recovery(unittest.TestCase):
    def exercise(self, name):
        from marsemu import B2500, House, connect_house
        from marsemu.fc41d.module import Fc41dConfig
        from marsemu.fc41d.net import Network
        key = bytes(range(16))
        image = Path(os.environ['FC41D_TARGET']).read_bytes()
        mcu, _ = build(Path(os.environ[name]).read_bytes(), image, activation=key)
        device = B2500(mcu, pv=[300, 300], control_kwargs=dict(
            strict=True, uid=bytes(range(12)), network=Network(http='offline', mqtt='offline', sockets='offline'),
            fc41d=Fc41dConfig(wifi_provisioned=False),
            fc41d_firmware=Path(os.environ['FC41D_STOCK']).read_bytes()))
        control = device.control
        radio = control.fc41d
        replies, commands = [], []

        def connect(prefix, timeout=45):
            def ready():
                return radio.ble_adv and radio.ble_name.startswith(prefix)
            device.run(timeout, until=ready)
            self.assertTrue(ready(), (device.time, radio.ble_name, control.machine.fault))
            device.run(2.4)
            control.ble_connect()
            device.run(2)

        def info():
            replies.clear()
            for _ in range(3):
                control.ble_write(bytes.fromhex('730623040153'))
                device.run(4, until=lambda: any(b'type=HMA-1' in x for x in replies))
                if any(b'type=HMA-1' in x for x in replies):
                    device.run(.5)
                    return
            self.fail('normal device info unavailable')

        def request(code):
            packet = trigger(code)
            for i in range(0, len(packet), 20):
                control.ble_write(packet[i:i+20])
                device.run(.06)

        try:
            connect_house(device, House({'A': 400}))
            control.on('ble_notify', lambda uuid, payload: replies.append(bytes(payload)))
            control.on('at', commands.append)
            connect('HM_B2500_')
            request(bytes(16))
            device.run(1)
            info()
            self.assertFalse(any('ota/init' in cmd for cmd in commands))
            # Corrupt the first complete frame. The MCU should reject it,
            # restore stock and accept a second maintenance request.
            request(key)
            connect('MF_B2500')
            frame = bytearray(chain(image)[1][0][0])
            frame[-1] ^= 1
            for i in range(0, len(frame), 396):
                control.ble_write(bytes(frame[i:i+396]))
                device.run(.04)
            connect('HM_B2500_')
            info()
            request(key)
            connect('MF_B2500')
            control.ble_write(bytes(frame[:128]))
            device.run(.4)
            radio.ble_disconnect()
            connect('HM_B2500_', 90)
            info()
            self.assertEqual(sum('ota/init' in cmd for cmd in commands), 2)
            self.assertFalse(any('ota/write' in s or 'ota/done' in s for s in commands))
            self.assertIsNone(radio.chip.updated)
            cpu = control.machine
            self.assertTrue(cpu.strict)
            self.assertEqual(cpu.reset_count, 1)
            self.assertFalse(cpu.fault or device.plant.afe.trips or device.plant.afe.bad_crc)
            self.assertFalse([v for v in cpu.violations() if not v.get('note')])
        finally:
            device.close()

    def test_v230(self):
        self.exercise('B2500_V230')

    def test_v232(self):
        self.exercise('B2500_STOCK')


class Activation(unittest.TestCase):
    def test_create_private_key(self):
        from tempfile import TemporaryDirectory
        from contextlib import redirect_stderr
        import io
        from devices.fc41d.__main__ import main
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'device.mfkey'
            main(['activation-key', str(path)])
            key = path.read_bytes()
            self.assertEqual(len(key), 16)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                main(['activation-key', str(path)])
            self.assertEqual(path.read_bytes(), key)
            with self.assertRaises(ValueError):
                trigger(key[:-1])

    def test_sender_switches_same_address(self):
        import asyncio
        import sys
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, patch
        from devices.fc41d.transport import transfer, BASE
        from .test_stream import sample

        key, image = bytes(range(16)), sample(2000)
        normal = SimpleNamespace(name='HM_B2500_0002', address='AA')
        service = SimpleNamespace(name='cached', address='AA')
        events = []

        class Scanner:
            @staticmethod
            async def find_device_by_address(address, timeout):
                return normal

            @staticmethod
            async def find_device_by_filter(matches, timeout):
                local_name = 'MF_B2500' if timeout == 45 else normal.name
                adv = SimpleNamespace(local_name=local_name)
                assert not matches(SimpleNamespace(address='AB'), adv)
                assert matches(service, adv)
                events.append(local_name)
                return service

        class Client:
            def __init__(self, dev):
                self.dev = dev

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def write_gatt_char(self, uuid, part, response):
                assert uuid == BASE.format('ff01') and response and len(part) <= 20
                events.append(part)

        fake = SimpleNamespace(BleakClient=Client, BleakScanner=Scanner)
        with patch.dict(sys.modules, bleak=fake), patch('asyncio.sleep'), \
                patch('devices.fc41d.transport.send', new_callable=AsyncMock) as send:
            asyncio.run(transfer('AA', image, 128, None, native=True, activation=key))
            send.assert_awaited_once()
            self.assertIs(send.await_args.args[0].dev, service)
        self.assertEqual(events, [trigger(key)[:20], trigger(key)[20:], 'MF_B2500', normal.name])

    def test_on_demand_layout(self):
        import shutil
        from devices.b2500.relay import BINDINGS, HOOKS
        from devices.b2500.build import checksum
        from .test_stream import sample

        if not shutil.which('arm-none-eabi-gcc') or not all(
                os.getenv(name) for name in ('B2500_STOCK', 'B2500_V230')):
            self.skipTest('requires both stock images and ARM GCC')
        for name in ('B2500_STOCK', 'B2500_V230'):
            stock = Path(os.environ[name]).read_bytes()
            key = bytes(range(16))
            image = sample(1633)
            result, manifest = build(stock, image, activation=key)
            self.assertTrue(manifest['on_demand'])
            self.assertEqual(len(result), len(stock))
            self.assertEqual(result[:0x7000], stock[:0x7000])
            self.assertEqual(result[0x7004:0x7008], checksum(result))
            self.assertIn(trigger(key), result)
            self.assertNotIn(key.hex(), str(manifest).lower())
            layout = BINDINGS[manifest['stock_sha256']]
            version = layout.version_query
            # All three callers must write back the returned state. A
            # leftover MOVS r0,#0 would silently discard a deferred save.
            sites = layout.accounting + (HOOKS[manifest['stock_sha256']].output_save,)
            for site in sites:
                self.assertNotEqual(stock[site:site+4], result[site:site+4])
                self.assertEqual(result[site+4:site+6], bytes.fromhex('00bf'))
                self.assertEqual(stock[site+6:site+10], result[site+6:site+10])
            self.assertEqual(result[version:version+6], stock[version:version+6])
            self.assertEqual(result, build(stock, image, activation=key)[0])
            self.assertNotEqual(result, build(stock, image, activation=bytes(16))[0])


class Captures(unittest.TestCase):
    def test_return_after_update(self):
        import json
        root = Path(__file__).parents[2] / 'verification/fc41d'
        report = json.loads((root / 'on-demand.json').read_text())
        upgrades = {r['version']: r for r in json.loads((root / 'native.json').read_text())
                    if r['target'] == 'official'}
        archive = json.loads((root / 'downgrade.json').read_text())
        downgrades = {(r['version'], r['build']['starting_radio']): r for r in archive['runs']}
        self.assertEqual(report['chunk'], 396)
        runs = report['runs']
        self.assertEqual(len(runs), 4)
        self.assertEqual({(r['version'], r['build']['starting_radio']) for r in runs},
                         {(v, r) for v in ('V230.7', 'V232.2') for r in ('202409090159', '202512040635')})
        for row in runs:
            build_info, check = row['build'], row['simulation']
            self.assertTrue(build_info['on_demand'] and check['installed'] and check['strict'])
            self.assertEqual(check['mcu_sha256'], build_info['sha256'])
            self.assertEqual(check['ota_sha256'], build_info['ota_sha256'])
            self.assertFalse(check['resets'] or check['bad_crc'] or check['trips'])
            self.assertTrue(all(v.get('note') for v in check['notes']))
            before, active, restored = check['advertisements']
            self.assertTrue(before[1].startswith('HM_B2500_'))
            self.assertEqual(active[1], 'MF_B2500')
            self.assertEqual(restored[1], before[1])
            self.assertLess(before[0], active[0])
            self.assertLess(active[0], check['staged_seconds'])
            self.assertLess(check['staged_seconds'], restored[0])
            self.assertLessEqual(restored[0] - check['staged_seconds'], 40)
            upgrade = build_info['starting_radio'] == '202409090159'
            self.assertEqual(row['target_radio'], '202512040647' if upgrade else '202409090159')
            self.assertNotEqual(check['radio_sha256'], check['ota_sha256'])
            self.assertFalse([v for v in check['notes'] if v['kind'] == 'uart'])
            self.assertEqual(check['info_sizes'], [92, 92])

            # Compare the complete transfer to the same package delivered
            # by the dedicated relay, independently of the timing builds.
            if upgrade:
                expected = upgrades[row['version']]['simulation']
            else:
                expected = downgrades[row['version'], build_info['starting_radio']]['simulation']
                self.assertEqual(row['target_application_sha256'], archive['target_application_sha256'])
            for field in ('radio_sha256', 'ota_sha256', 'bytes', 'blocks', 'ble_writes'):
                self.assertEqual(check[field], expected[field], field)

            prefix = 'timing-' if upgrade else 'downgrade-timing-'
            normal = json.loads((root / (prefix + row['version'][1:4] + '.json')).read_text())
            self.assertEqual(normal['candidate']['image'], check['mcu_sha256'])
            self.assertEqual(normal['stock']['image'], build_info['stock_sha256'])
            self.assertEqual(normal['marsemu'], check['marsemu'])
            for side in ('stock', 'candidate'):
                self.assertTrue(normal[side]['strict'])
                self.assertFalse(normal[side]['fault'] or normal[side]['resets'])
