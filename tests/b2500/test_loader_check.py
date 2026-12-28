"""Stock BLE identification and trusted loader readback are distinct checks."""
import asyncio
from functools import reduce
from operator import xor
import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from devices.b2500 import loader_check as loader
from devices.fc41d.transport import BASE

# Unmodified HMA-1 application replies using Marsemu's deterministic test UID.
PREFIX = b's\\#\x04type=HMA-1,id=000102030405060708090a0b,mac=c8478c000002,version='
REPLIES = (
    (PREFIX+b'230.7,uboot_version=1076', ('230.7', 107)),
    (PREFIX+b'230.7,uboot_version=1089', ('230.7', 108)),
    (PREFIX+b'232.2,uboot_version=1071', ('232.2', 107)),
    (PREFIX+b'232.2,uboot_version=108>', ('232.2', 108)),
    (PREFIX+b'223.1,uboot_version=1072', ('223.1', 107)),
)


class LoaderCheck(unittest.TestCase):
    def test_info(self):
        for frame, expected in REPLIES:
            self.assertEqual(loader.parse_info(frame), expected)
        wrong = frame.replace(b'HMA-1',b'HMJ-1')[:-1]
        wrong += bytes([reduce(xor, wrong)])
        for bad in (frame[:-1], frame+b'X', frame[:-1]+b'0', b'', wrong):
            with self.assertRaises(ValueError):
                loader.parse_info(bad)

    def test_query_sends_only_info(self):
        client = AsyncMock()
        client.services = MagicMock()
        tx, rx = MagicMock(properties=['write']), MagicMock(properties=['notify'])
        service = client.services.get_service.return_value
        service.get_characteristic.side_effect = {BASE.format('ff01'):tx, BASE.format('ff02'):rx}.get

        async def send(*args, **kwargs):
            notify = client.start_notify.await_args.args[1]
            notify(rx, b'unrelated')
            notify(rx, REPLIES[0][0])

        client.write_gatt_char.side_effect = send
        self.assertEqual(asyncio.run(loader.query(client)), ('230.7', 107))
        client.write_gatt_char.assert_awaited_once_with(tx, bytes.fromhex('730623040153'), response=True)
        client.stop_notify.assert_awaited_once_with(rx)

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'needs both stock images')
    def test_verdicts(self):
        a,b = [Path(os.environ[name]).read_bytes() for name in ('B2500_V230','B2500_STOCK')]
        for image, other, version in ((a,b,107),(b,a,108)):
            with patch.object(loader, 'probe', return_value=('230.7',version)):
                self.assertEqual(loader.check(image, address='test')['status'], 'unverified')
                self.assertEqual(loader.check(other, address='test')['status'], 'version_mismatch')
            self.assertEqual(loader.check(image, readback=image[:0x7000])['status'], 'match')
            self.assertEqual(loader.check(image, readback=other[:0x7000])['status'], 'loader_mismatch')
            with self.assertRaises(ValueError):
                loader.check(image, readback=image)
        if os.getenv('B2500_ARCHIVE'):
            old = (Path(os.environ['B2500_ARCHIVE'])/'B2500V23_All_V222.1.bin').read_bytes()
            self.assertEqual(loader.check(a, readback=old[:0x7000])['status'], 'loader_mismatch')
            self.assertNotEqual(a[0x2948:0x2964], old[0x2948:0x2964])
