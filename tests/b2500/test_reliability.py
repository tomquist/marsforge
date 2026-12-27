import os
from pathlib import Path
import unittest

from devices.b2500.build import build
from devices.b2500.reliability import edits


class ReliabilityTests(unittest.TestCase):
    def test_strict_options(self):
        self.assertEqual(edits({}), [])
        self.assertEqual(edits({"private_clock": False}), [])
        for value in (0, 1, None, "true", [], {}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                edits({"private_clock": value})
        for value in (True, 9, 60, 120, "15", 10.0, None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                edits({"http_timeout_s": value})

    def test_clock(self):
        for domain in ("a", "lab.test", "hamedata.com"):
            [(addr, old, new)] = edits({"private_clock": True, "http_domain": domain})
            self.assertEqual(addr, 0x2FBAC)
            self.assertEqual(len(old), len(new))
            self.assertEqual(new.rstrip(b"\0"), b"http://%s." + domain.encode()
                             + b"/app/neng/getDateInfo%s.php?clock=1")
            self.assertTrue(new.endswith(b"\0"))
        with self.assertRaises(ValueError):
            edits({"private_clock": True, "http_domain": "%n"})

    def test_timeout(self):
        for timeout in (10, 59):
            changes = edits({"http_timeout_s": timeout})
            self.assertEqual([offset for offset, _, _ in changes], [0x12CC8, 0x12CF4])
            for (_, old, new), name in zip(changes, ("GET", "READ")):
                self.assertEqual(len(old), len(new))
                self.assertEqual(new, f"AT+QHTTP{name}={timeout}\r\n\0".encode())


@unittest.skipUnless(os.getenv("B2500_STOCK"), "requires B2500_STOCK V232")
class ReliabilityStockTests(unittest.TestCase):
    def setUp(self):
        image = Path(os.environ["B2500_STOCK"]).read_bytes()
        self.image, _ = build(image, dict(private_clock=True, http_domain="lab.test", http_timeout_s=15))

    def test_composed(self):
        self.assertEqual(self.image.count(b".lab.test/"), 5)
        self.assertNotIn(b"php?uid=", self.image)
        self.assertIn(b"php?clock=1\0", self.image)
        for verb in (b"GET", b"READ"):
            for timeout in (b"15", b"60"):
                self.assertEqual(self.image.count(b"AT+QHTTP" + verb + b"=" + timeout + b"\r\n\0"), 1)

    @unittest.skipUnless(os.getenv("B2500_MARSEMU"), "opt in to offline Marsemu simulation")
    def test_clock_and_reconnect(self):
        from marsemu import B2500, House, connect_house
        from marsemu.fc41d.net import Network

        from datetime import datetime
        from devices.b2500.clock import body
        network = Network()
        network.fake_cloud = False
        network.add_http_rule(r'^http://eu\.lab\.test/app/neng/getDateInfoeu\.php\?clock=1$',
                              200, body(datetime(2026, 1, 1)))
        device = B2500(self.image, pv=[300, 300],
                       control_kwargs={"network": network, "strict": True, "uid": bytes(range(12))})
        self.addCleanup(device.close)
        connect_house(device, House({"A": 400}))
        commands = []
        replies, subscriptions, topics = [], [], []
        module = device.control.fc41d

        def observe(line):
            if line.startswith(("AT+QHTTPGET=", "AT+QHTTPREAD=")) or "getDateInfo" in line:
                commands.append(line)

        def subscribe(topic):
            topics.append(topic)
            subscriptions.append(device.time)
            device.sim.after(6, lambda: device.control.mqtt_inject(topic, "cd=1"))

        def publish(topic, payload):
            if "/device/" in topic and b"pe=" in payload:
                replies.append(device.time)

        device.control.on("at", observe)
        device.control.on("mqtt_subscribe", subscribe)
        device.control.on("mqtt_publish", publish)
        device.sim.after(36, lambda: module._mqtt_drop(module.mqtt[0], 1))
        device.run(68)
        self.assertEqual(len(subscriptions), 2, (subscriptions, replies, commands))
        self.assertLess(subscriptions[0], 36)
        self.assertGreater(subscriptions[1], 36)
        # One MQTT packet can be lost during strict radio startup. If needed
        # retry a single status request after confirming resubscription.
        if not any(t > 36 for t in replies):
            device.control.mqtt_inject(topics[-1], "cd=1")
            device.run(5)
        self.assertFalse([v for v in device.control.machine.violations() if not v['note']])
        self.assertEqual(commands[:3], [
            'AT+QHTTPCFG="url","http://eu.lab.test/app/neng/getDateInfoeu.php?clock=1"',
            'AT+QHTTPGET=15', 'AT+QHTTPREAD=15'], (commands, replies))
        self.assertTrue(any(t < 36 for t in replies))
        self.assertTrue(any(t > 36 for t in replies), (subscriptions, replies))
