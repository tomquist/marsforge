import asyncio
from dataclasses import asdict, replace
from hashlib import sha256
import json
from struct import pack_into
import unittest
from unittest.mock import patch
from zlib import crc32

from devices.fc41d.__main__ import read_plan
from devices.fc41d.native import chain
from devices.fc41d.stream import BLOCK, DONE, HEADER, INIT, LIMIT, Plan, Relay, frames
from devices.fc41d.transport import Bench, send


def sample(size):
    data = bytearray(size)
    data[:4] = b'RBL\0'
    data[12:16] = b'app\0'
    for i in range(96, size):
        data[i] = i % 256
    pack_into('<4I', data, 76, crc32(data[96:]), 0, size, size - 96)
    pack_into('<I', data, 92, crc32(data[:92]))
    return bytes(data)


class Transfer(unittest.TestCase):
    def setUp(self):
        self.image = sample(2 * BLOCK + 1)
        self.plan = Plan.from_image(self.image)
        self.calls = []
        self.relay = Relay(self.plan, lambda data, *args: self.calls.append(data))
        self.relay.initialize()

    def test_sizes(self):
        for size in (97, BLOCK - 1, BLOCK, BLOCK + 1, LIMIT):
            image = sample(size)
            requests = []
            receiver = Relay(Plan.from_image(image), lambda *args: requests.append(args))
            receiver.initialize()
            for frame, ack in frames(image):
                receiver.accept(frame)
                self.assertEqual(requests[-3][1], b'>\r\n')
                self.assertEqual(requests[-2][0], frame[HEADER.size:])
                self.assertIn(ack.hex().encode(), requests[-1][0])
            self.assertEqual(b''.join(r[0] for r in requests[2::3]), image)
            receiver.finish()
            self.assertEqual(requests[0][0], INIT + b'\r\n')
            self.assertEqual(requests[-1][0], DONE + b'\r\n')
            with self.assertRaises(ValueError):
                receiver.finish()

    def test_integrity(self):
        for image in (b'', bytes(100), self.image[:-1], self.image + b'x',
                      self.image[:-1] + b'x', sample(LIMIT + 1)):
            with self.assertRaises(ValueError):
                Plan.from_image(image)
        raw = json.dumps(asdict(self.plan)).encode()
        digest = sha256(raw).hexdigest()
        self.assertEqual(read_plan(raw, digest), self.plan)
        with self.assertRaises(ValueError):
            read_plan(raw + b' ', digest)

    def test_out_of_order_duplicate_corrupt_short(self):
        a, b, _ = [frame for frame, _ in frames(self.image)]
        for sequence in ([b], [a, a], [a[:-1]], [a[:-1] + b'x']):
            self.setUp()
            with self.assertRaises(ValueError):
                for frame in sequence:
                    self.relay.accept(frame)
            with self.assertRaises(ValueError):
                self.relay.finish()
            self.assertNotIn(DONE + b'\r\n', self.calls)

    def test_wrong_digest(self):
        self.relay.plan = replace(self.plan, digest='0'*64)
        for frame, _ in frames(self.image):
            self.relay.accept(frame)
        with self.assertRaises(ValueError):
            self.relay.finish()
        self.assertNotIn(DONE + b'\r\n', self.calls)

    def test_no_retry_after_ambiguous_write(self):
        for fail in range(4):
            calls = []
            def link(data, response, timeout):
                calls.append(data)
                if len(calls) == fail + 1:
                    raise TimeoutError
            relay = Relay(self.plan, link)
            frame, _ = next(frames(self.image))
            with self.assertRaises(TimeoutError):
                relay.initialize()
                relay.accept(frame)
            with self.assertRaises(ValueError):
                relay.accept(frame)
            self.assertEqual(len(calls), fail + 1)


class Wire(unittest.TestCase):
    def test_bench(self):
        image = sample(4097)
        packets = iter(frames(image))
        pending = bytearray()
        sent = []
        class Port:
            def write(self, data):
                sent.append(data)
                if data == b'AT+QVERSION\r\n':
                    pending.extend(b'+QVERSION:FC41DAAR18A04M02_HM.bin_202409090159\r\n')
                if data == b'AT+QFOTA=?\r\n':
                    pending.extend(b'+QFOTA: ("ota/init","ota/write","ota/done")[,(1-3072)]\r\n')
                pending.extend(b'>\r\n' if b'ota/write' in data else b'OK\r\n')
                if data.startswith(b'AT+QBLEGATTSNTFY'):
                    pending.extend(next(packets, (b'',))[0])
                return len(data)

            def read(self, size):
                data = bytes(pending[:min(7, size)])
                del pending[:len(data)]
                return data

        def ready():
            pending.extend(b'+QBLESTAT:CONNECTED\r\n+QBLEMTU:<512>\r\n\x01\x00')
            pending.extend(next(packets)[0])

        Bench(Port()).receive(Plan.from_image(image), ready)
        self.assertEqual(sent[-1], DONE + b'\r\n')
        self.assertEqual(b''.join(d for d in sent if not d.startswith(b'AT+')), image)

    def test_ble_packetization_and_wrong_ack(self):
        image = sample(3350)
        class Client:
            is_connected = True
            properties = ['write', 'notify']
            def __init__(self, fail):
                self.fail = fail
                self.services = self
                self.wire = bytearray()
                self.expected = list(frames(image))
            def get_service(self, uuid):
                return self
            get_characteristic = get_service
            async def start_notify(self, rx, notify):
                self.notify = notify
            async def stop_notify(self, rx):
                pass
            async def write_gatt_char(self, tx, part, response):
                assert response and len(part) <= 20
                self.wire.extend(part)
                frame, ack = self.expected[0]
                if len(self.wire) >= len(frame):
                    assert frame == self.wire
                    self.wire.clear()
                    self.expected.pop(0)
                    self.notify(None, b'bad' if self.fail else ack)
        with patch('asyncio.sleep'):
            good = Client(False)
            asyncio.run(send(good, image, 20))
            self.assertFalse(good.expected)
            native = Client(False)
            native.expected = chain(image)[1]
            asyncio.run(send(native, image, 20, native=True))
            self.assertFalse(native.expected)
            bad = Client(True)
            with self.assertRaises(ValueError):
                asyncio.run(send(bad, image, 20))
            self.assertEqual(len(bad.expected), 1)


class Captures(unittest.TestCase):
    def test_installs(self):
        from pathlib import Path
        root = Path(__file__).parents[2] / 'verification/fc41d'
        for name, size in [('official', 682928), ('local', 563152)]:
            data = json.loads((root / (name + '.json')).read_text())
            self.assertTrue(data['installed'])
            self.assertFalse(data['wifi_provisioned'])
            self.assertEqual(data['bytes'], size)
            self.assertNotEqual(data['stock_sha256'], data['ota_sha256'])
            blocks = [min(BLOCK, size - i) for i in range(0, size, BLOCK)]
            self.assertEqual(data['blocks'], len(blocks))
            self.assertEqual(data['ble_writes'], sum((n + HEADER.size + 383) // 384 for n in blocks))
