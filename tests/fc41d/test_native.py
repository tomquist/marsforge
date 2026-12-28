"""Wire format and optional strict, real-firmware rejection tests."""
from hashlib import sha256
import os
from shutil import which
from pathlib import Path
from struct import pack
import unittest

from devices.b2500 import relay
from devices.b2500.build import checksum
from devices.fc41d.native import BLOCK, chain
from .test_stream import sample


class Native(unittest.TestCase):
    def test_pinned_frames(self):
        for size in (97, BLOCK-1, BLOCK, BLOCK+1, 3*BLOCK+37):
            image = sample(size)
            expected, frames = chain(image)
            data = bytearray()
            for frame, ack in frames:
                self.assertEqual(frame[:12], pack('<4sII', b'MFQ2', len(data), size))
                self.assertEqual(sha256(frame).digest(), expected)
                data.extend(frame[12:-32])
                expected = frame[-32:]
                self.assertEqual(ack, pack('<4sI', b'MFQ2', len(data)))
            self.assertEqual(expected, bytes(32))
            self.assertEqual(data, image)

    def test_invalid_images(self):
        with self.assertRaises(ValueError):
            relay.build(bytes(100), sample(1024))
        with self.assertRaises(ValueError):
            chain(sample(2048)[:-1])

    def test_build(self):
        if not which('arm-none-eabi-gcc') or not all(os.getenv(s) for s in ('B2500_V230', 'B2500_STOCK')):
            self.skipTest('set B2500_V230 and B2500_STOCK and install ARM GCC')
        for name in ('B2500_V230', 'B2500_STOCK'):
            stock = Path(os.environ[name]).read_bytes()
            image = sample(1633)
            output, report = relay.build(stock, image)
            self.assertEqual(len(output), len(stock))
            self.assertEqual(output[:0x7000], stock[:0x7000])
            self.assertEqual(output[0x7004:0x7008], checksum(output))
            self.assertIn(chain(image)[0], output)
            self.assertLessEqual(report['code_bytes'], report['slot_bytes'])
            self.assertEqual(relay.build(stock, image)[0], output)
            with self.assertRaises(ValueError):
                relay.build(output, image)
            with self.assertRaises(ValueError):
                relay.build(stock, image, radio='unknown')
            for radio, identity in relay.RADIOS.items():
                candidate, metadata = relay.build(stock, image, radio=radio)
                self.assertEqual(metadata['starting_radio'], radio)
                self.assertIn(b'+QVERSION:' + identity.encode() + b'\r\nOK\r\n', candidate)
                self.assertEqual(candidate == output, radio == relay.DEFAULT_RADIO)
                self.assertEqual(metadata['root'], report['root'])


@unittest.skipUnless(os.getenv('FC41D_REJECTION'), 'opt-in dual processor rejection run')
class Rejection(unittest.TestCase):
    def exercise(self, name, fault):
        from marsemu import B2500, House, connect_house
        from marsemu.fc41d.module import Fc41dConfig
        from marsemu.fc41d.net import Network
        image = Path(os.environ['FC41D_TARGET']).read_bytes()
        mcu, _ = relay.build(Path(os.environ[name]).read_bytes(), image)
        device = B2500(mcu, pv=[300, 300], control_kwargs=dict(
            strict=True, uid=bytes(range(12)), network=Network(http='offline', mqtt='offline', sockets='offline'),
            fc41d=Fc41dConfig(wifi_provisioned=False), fc41d_firmware=Path(os.environ['FC41D_STOCK']).read_bytes()))
        try:
            connect_house(device, House({'A': 400}))
            control = device.control
            radio = control.fc41d
            commands, replies = [], []
            control.on('at', commands.append)
            control.on('ble_notify', lambda uuid, payload: replies.append((uuid, bytes(payload))))
            device.run(40, until=lambda: radio.ble_adv)
            self.assertTrue(radio.ble_adv)
            control.ble_connect()
            device.run(1)
            _, frames = chain(image)

            def send(frame):
                for i in range(0, len(frame), 396):
                    control.ble_write(frame[i:i+396])
                    device.run(.04)
                device.run(3, until=lambda: bool(replies))

            first, ack = frames[0]
            send(first)
            self.assertEqual(replies, [('ff02', ack)])
            replies.clear()
            if fault == 'hot_timeout':
                # Stop in the middle of block two and check both thermal
                # interlocks while the MCU is waiting for the rest.
                afe = device.plant.afe
                self.assertEqual(afe.fets(), 3)
                control.ble_write(frames[1][0][:128])
                device.plant.override('ntc1', 85)
                device.run(5)
                self.assertEqual(set(afe.trips), {'OTC', 'OTD'})
                self.assertEqual((afe.balancing(), afe.fets()), (0, 0))
                device.plant.override('ntc1', None)
                device.run(43)
                self.assertFalse(afe.trips)
                self.assertEqual(afe.fets(), 3)
                # The remaining bytes must no longer complete this block.
                send(frames[1][0][128:])
            else:
                corrupt = bytearray(frames[1][0])
                corrupt[52] ^= 1
                send(first if fault == 'replay' else bytes(corrupt))
            send(frames[1][0])
            self.assertFalse(replies)
            self.assertEqual(sum('ota/write' in s for s in commands), 1)
            self.assertFalse(any('ota/done' in s for s in commands))
            self.assertIsNone(radio.chip.updated)
            self.assertFalse(control.machine.fault)
            self.assertEqual(control.machine.reset_count, 1)
            self.assertFalse([v for v in control.machine.violations() if not v.get('note')])
        finally:
            device.close()

    def test_replay(self):
        self.exercise('B2500_V230', 'replay')

    def test_corruption(self):
        self.exercise('B2500_STOCK', 'corrupt')

    def test_hot_timeout(self):
        for name in ('B2500_V230', 'B2500_STOCK'):
            with self.subTest(stock=name):
                self.exercise(name, 'hot_timeout')


class Captures(unittest.TestCase):
    def test_native_installations(self):
        import json
        root = Path(__file__).parents[2] / 'verification/fc41d'
        records = json.loads((root / 'native.json').read_text())
        self.assertEqual(len(records), 4)
        self.assertEqual({(r['version'], r['target']) for r in records},
                         {(v, t) for v in ('V230.7', 'V232.2') for t in ('official', 'local')})
        for row in records:
            build, sim = row['build'], row['simulation']
            bench = json.loads((root / (row['target']+'.json')).read_text())
            self.assertEqual(build['stock_sha256'],
                             (relay.BASIC if row['version'] == 'V230.7' else relay.LOCAL).sha256)
            self.assertEqual(sim['mcu_sha256'], build['sha256'])
            self.assertEqual(sim['radio_sha256'], bench['stock_sha256'])
            self.assertEqual(sim['ota_sha256'], build['ota_sha256'])
            self.assertEqual(sim['ota_sha256'], bench['ota_sha256'])
            self.assertEqual(sim['bytes'], bench['bytes'])
            self.assertTrue(sim['strict'] and sim['installed'] and sim['marsemu'])
            self.assertFalse(sim['resets'] or sim['trips'] or sim['bad_crc'])
            self.assertTrue(all(v.get('note') for v in sim['notes']))
            lengths = [min(BLOCK, sim['bytes']-i) for i in range(0, sim['bytes'], BLOCK)]
            self.assertEqual(sim['blocks'], len(lengths))
            chunk = row['chunk']
            self.assertEqual(sim['ble_writes'], sum((n+44+chunk-1)//chunk for n in lengths))
