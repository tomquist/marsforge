"""Opt-in loopback MQTT test with real firmware and a simulated battery."""
import asyncio
import os
import threading
import unittest

from devices.b2500.passthrough import local


@unittest.skipUnless(os.getenv('B2500_PASSTHROUGH_IMAGE'), 'requires lab firmware and MQTT extras')
class RoutingTest(unittest.IsolatedAsyncioTestCase):
    async def test_control_round_trip(self):
        from amqtt.broker import Broker
        from marsemu import B2500, House, connect_house
        from marsemu.fc41d.net import Network

        port = 28733
        broker = Broker({'listeners': {'default': {'type': 'tcp', 'bind': f'127.0.0.1:{port}'}},
                         'plugins': {'amqtt.plugins.authentication.AnonymousAuthPlugin': {'allow_anonymous': True}}})
        await broker.start()
        self.addAsyncCleanup(broker.shutdown)
        loop = asyncio.get_running_loop()
        ready = loop.create_future()
        stop = threading.Event()

        def run():
            network = Network(mqtt='broker', broker=('127.0.0.1', port), broker_auth=('', ''),
                              http='offline', sockets='offline')
            device = B2500(os.environ['B2500_PASSTHROUGH_IMAGE'], pv=[300, 300],
                           control_kwargs={'network': network, 'uid': bytes(range(12))})
            try:
                connect_house(device, House({'A': 400}))
                topics = []
                device.control.on('mqtt_subscribe', topics.append)
                device.run(45, until=lambda: bool(topics))
                device.run(6)
                root, model, _, ident, _ = topics[0].split('/')
                if root != 'plant' or model != 'HMA-1':
                    raise ValueError('expected lab topic')
                loop.call_soon_threadsafe(ready.set_result, ident)
                device.run(90, until=stop.is_set)
            finally:
                device.close()

        task = asyncio.create_task(asyncio.to_thread(run))
        try:
            finished, _ = await asyncio.wait((task, ready), return_when=asyncio.FIRST_COMPLETED)
            if task in finished:
                await task
                self.fail('emulator stopped before subscription')
            for field, target in [('surplus', 'ON'), ('fktc', 'ON'), ('fktc', 'OFF'), ('surplus', 'OFF')]:
                old = await asyncio.to_thread(local, 'plant', ready.result(),
                                              target if field == 'fktc' else None, port,
                                              surplus=target if field == 'surplus' else None,
                                              allow_export=field == 'surplus' and target == 'ON')
                self.assertEqual(old, 'OFF' if target == 'ON' else 'ON')
                await asyncio.sleep(2)
        finally:
            stop.set()
            await task
