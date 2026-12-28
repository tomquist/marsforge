"""Opt-in probes for the FC41D's own UART bridge. No B2500 attached."""
import os
from pathlib import Path
import unittest

from devices.fc41d.simulation import Radio, SERVICE


@unittest.skipUnless(os.getenv('FC41D_BRIDGE'), 'set FC41D_BRIDGE to radio RBL paths separated by os.pathsep')
class Transparent(unittest.TestCase):
    def test_round_trip(self):
        for path in os.environ['FC41D_BRIDGE'].split(os.pathsep):
            with self.subTest(path=path):
                radio = Radio(Path(path).read_bytes())
                for cmd in SERVICE:
                    radio.command(cmd + b'\r\n', b'OK\r\n', 5)
                module = radio.module
                radio.wait(lambda: module.ble_adv, 8)
                module.ble_connect()
                radio.wait(lambda: module.ble_settled, 5)
                radio.advance(.35)

                def exchange(data, *, ble=False):
                    radio.rx.clear()
                    radio.notifications.clear()
                    if ble:
                        module.ble_write(data, 'ff01')
                    else:
                        module.on_tx(data)
                    radio.advance(.65)
                    self.assertTrue(module.ble_connected)
                    return bytes(radio.rx), list(radio.notifications)

                ok = (b'OK\r\n', [])
                self.assertIn(b'+QVERSION:', exchange(b'AT+QVERSION\r\n')[0])
                self.assertEqual(exchange(b'AT+QBLETRANMODE=ff02\r\n'), ok)
                self.assertEqual(exchange(b'AT\r\n'), (b'', [('ff02', b'AT\r\n')]))
                inbound = b'\x00\x01test\xff\x00'
                outbound = b'\x00\x02test\xff\x00'
                self.assertEqual(exchange(inbound, ble=True), (inbound, []))
                self.assertEqual(exchange(outbound), (b'', [('ff02', outbound)]))
                radio.advance(1.2)
                self.assertEqual(exchange(b'+++'), ok)
                radio.advance(1.2)
                self.assertEqual(exchange(b'AT\r\n'), ok)
