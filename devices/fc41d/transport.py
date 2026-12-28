"""BLE central and exclusive UART bench adapter. No IP transport."""
import asyncio
import re
import time

from .native import chain, write_interval
from .simulation import SERVICE
from .stream import MAGIC, Relay, frames

BASE = '0000{}-0000-1000-8000-00805f9b34fb'


async def send(client, image, chunk, progress=None, *, native=False):
    if not 20 <= chunk <= 509:
        raise ValueError('use a BLE write size between 20 and 509')
    service = client.services.get_service(BASE.format('ff00'))
    if service is None:
        raise ValueError('missing FC41D service')
    tx = service.get_characteristic(BASE.format('ff01'))
    rx = service.get_characteristic(BASE.format('ff02'))
    if not tx or not rx or 'write' not in tx.properties or 'notify' not in rx.properties:
        raise ValueError('missing write or notify characteristic')
    replies = asyncio.Queue()
    await client.start_notify(rx, lambda _, payload: replies.put_nowait(bytes(payload)))
    try:
        if native:
            # Leave time for the module to settle and forward the CCCD.
            await asyncio.sleep(1.25)
        for frame, expected in (chain(image)[1] if native else frames(image)):
            for i in range(0, len(frame), chunk):
                part = frame[i:i+chunk]
                await asyncio.wait_for(client.write_gatt_char(tx, part, response=True), 5)
                await asyncio.sleep(write_interval(chunk) if native else max(.03, len(part) / 11000))
            if await asyncio.wait_for(replies.get(), 15) != expected:
                raise ValueError('unexpected BLE acknowledgement')
            if progress:
                progress(int.from_bytes(expected[4:], 'little'), len(image))
        # Unsubscribing immediately can echo CCCD bytes onto the AT UART
        # while the relay is waiting for the submission response.
        await asyncio.sleep(1)
    finally:
        if client.is_connected:
            await client.stop_notify(rx)


async def transfer(address, image, chunk, progress, *, native=False, activation=None):
    from bleak import BleakClient, BleakScanner
    if not 20 <= chunk <= 509:
        raise ValueError('use a BLE write size between 20 and 509')
    name = "MF_B2500" if native else "MF_FC41D"
    if activation is not None:
        from devices.b2500.relay import trigger
        chain(image)  # Reject malformed images before interrupting normal service.
        request = trigger(activation)
        device = await BleakScanner.find_device_by_address(address, timeout=10)
        if not native or device is None or not (device.name or '').startswith('HM_B2500_'):
            raise ValueError('select the normal B2500 BLE address')
        async with BleakClient(device) as client:
            await asyncio.sleep(1.5)
            for i in range(0, len(request), 20):
                await client.write_gatt_char(BASE.format('ff01'), request[i:i+20], response=True)
                await asyncio.sleep(.06)
        # The radio cycles power, then advertises with its maintenance name.
        # Use the current advertisement rather than the OS name cache.
        device = await BleakScanner.find_device_by_filter(
            lambda dev, adv: dev.address.lower() == address.lower() and adv.local_name == name,
            timeout=45)
    else:
        device = await BleakScanner.find_device_by_address(address, timeout=10)
        if device and device.name != name:
            device = None
    if device is None:
        raise ValueError(f'no {name} service at selected BLE address')
    async with BleakClient(device) as client:
        await send(client, image, chunk, progress, native=native)
    if activation is not None:
        restored = await BleakScanner.find_device_by_filter(
            lambda dev, adv: dev.address.lower() == address.lower()
            and (adv.local_name or '').startswith('HM_B2500_'), timeout=100)
        if restored is None:
            raise TimeoutError('staged, but normal BLE did not reappear. Check the device before retrying')


class Bench:
    def __init__(self, port):
        self.port = port

    def read(self, size, deadline):
        data = bytearray()
        while len(data) < size:
            if time.monotonic() >= deadline:
                raise TimeoutError('UART timeout, restart from a fresh radio boot')
            data.extend(self.port.read(size - len(data)))
        return bytes(data)

    def command(self, data, expected, timeout):
        if self.port.write(data) != len(data):
            raise OSError('short UART write')
        deadline = time.monotonic() + timeout
        replies = []
        while True:
            line = bytearray()
            while not line.endswith(b'\r\n'):
                if len(line) > 256:
                    raise ValueError('unexpected UART traffic')
                line.extend(self.read(1, deadline))
            if line == expected:
                return replies
            if line == b'\r\n' or line.startswith(b'+QBLEMTU:'):
                continue
            if line.startswith((b'+QVERSION:', b'+QFOTA:')):
                replies.append(bytes(line))
                continue
            raise ValueError('radio error, disconnect or unexpected traffic')

    def receive(self, plan, ready, progress=None):
        version = self.command(b'AT+QVERSION\r\n', b'OK\r\n', 5)
        if version != [b'+QVERSION:FC41DAAR18A04M02_HM.bin_202409090159\r\n']:
            raise ValueError('bench relay requires verified stock 202409090159')
        capability = self.command(b'AT+QFOTA=?\r\n', b'OK\r\n', 5)
        if capability != [b'+QFOTA: ("ota/init","ota/write","ota/done")[,(1-3072)]\r\n']:
            raise ValueError('unexpected QFOTA capabilities')
        for line in SERVICE[:-1]:
            self.command(line + b'\r\n', b'OK\r\n', 10)
        relay = Relay(plan, self.command)
        relay.initialize()
        self.command(SERVICE[-1] + b'\r\n', b'OK\r\n', 10)
        ready()
        # The radio forwards the notification subscription as a raw CCCD.
        deadline = time.monotonic() + 45
        first = bytearray()
        while not first.endswith(MAGIC):
            first.extend(self.read(1, deadline))
            if len(first) > 256:
                raise ValueError('invalid connection preamble')
        if not re.fullmatch(rb'\+QBLESTAT:CONNECTED\r\n(?:\+QBLEMTU:<[0-9]+>\r\n|\x01\x00)*MFQ1', first):
            raise ValueError('unexpected connection preamble')
        prefix = MAGIC
        while relay.state == 'receiving':
            body = self.read(relay.frame_size - len(prefix), time.monotonic() + 30)
            relay.accept(prefix + body)
            prefix = b''
            if progress:
                progress(relay.offset, plan.size)
        relay.finish()
