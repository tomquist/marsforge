"""Opt-in loopback integration with actual firmware. Requires an unused port."""
import asyncio
import json
import os
import threading
import unittest

from devices.b2500.live import run
from devices.b2500.passthrough import local
from devices.b2500.clock import body
from datetime import datetime


@unittest.skipUnless(os.getenv('B2500_BROKER_IMAGE'), 'requires V232 extended image and MQTT extras')
class BrokerTest(unittest.IsolatedAsyncioTestCase):
    async def test_poll_and_discover(self):
        import paho.mqtt.client as mqtt
        from amqtt.broker import Broker
        from marsemu import B2500, House, connect_house
        from marsemu.fc41d.net import Network

        port = 28731
        broker = Broker({'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                         'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}})
        await broker.start()
        self.addAsyncCleanup(broker.shutdown)
        listener = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        updates = {}
        listener.on_message = lambda c, u, msg: updates.update({msg.topic: json.loads(msg.payload)})
        listener.connect('127.0.0.1', port)
        listener.loop_start()
        self.addCleanup(listener.loop_stop)
        self.addCleanup(listener.disconnect)
        listener.subscribe([('homeassistant/#', 1), ('b2500/#', 0)])
        done = threading.Event()
        loop = asyncio.get_running_loop()
        subscribed = loop.create_future()

        clock_requests = []

        def clock_reply(url, request):
            clock_requests.append(url)
            return body(datetime(2026, 6, 1, 12, 0))

        def emulate():
            net = Network(mqtt='broker', broker=('127.0.0.1', port), broker_auth=('', ''))
            net.add_http_rule(r'/getDateInfoeu\.php\?clock=1$', 200, clock_reply)
            dev = B2500(os.environ['B2500_BROKER_IMAGE'], pv=[300, 300],
                         control_kwargs={'network': net, 'uid': bytes(range(12))})
            try:
                connect_house(dev, House({'A': 400}))
                topics = []
                dev.control.on('mqtt_subscribe', topics.append)
                dev.run(40, until=lambda: bool(topics))
                dev.run(6)
                loop.call_soon_threadsafe(subscribed.set_result, topics[0].split('/')[3])
                dev.run(80, until=done.is_set)
            finally:
                dev.close()

        task = asyncio.create_task(asyncio.to_thread(emulate))
        try:
            finished, _ = await asyncio.wait((task, subscribed), return_when=asyncio.FIRST_COMPLETED)
            if task in finished:
                await task
                self.fail('emulator stopped before subscription')
            await asyncio.to_thread(run, 'plant', subscribed.result(), 'lab', once=True, port=port)
            self.assertEqual(len([t for t in updates if t.startswith('homeassistant/')]), 78)
            self.assertEqual(updates['b2500/lab/electrical']['ntc1'], 3129)
            self.assertEqual(updates['b2500/lab/runtime']['pe'], 50)
            self.assertIn('spread', updates['b2500/lab/cells'])
            self.assertTrue(clock_requests)
            for target in ['ON', 'OFF']:
                previous = await asyncio.to_thread(local, 'plant', subscribed.result(), target, port)
                self.assertEqual(previous, 'OFF' if target == 'ON' else 'ON')
        finally:
            done.set()
            await task
