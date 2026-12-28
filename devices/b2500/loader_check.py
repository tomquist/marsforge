"""Read-only preflight for integrated images. No update-mode or flash commands."""
import asyncio
from functools import reduce
from operator import xor
import re

from core.bundles import digest
from .ota import HEADER
from .profile.targets import BASIC, LOCAL

VERSIONS = {BASIC.sha256: 107, LOCAL.sha256: 108}
INFO = bytes.fromhex('73 06 23 04 01 53')


def parse_info(packet):
    if (not 5 <= len(packet) <= 255 or packet[:4] != bytes((0x73, len(packet), 0x23, 4))
            or reduce(xor, packet)):
        raise ValueError('invalid BLE device-info frame')
    match = re.fullmatch(rb'type=HMA-1,id=[0-9a-fA-F]+,mac=[0-9a-fA-F]{12},'
                         rb'version=([0-9]+\.[0-9]+),uboot_version=([0-9]{1,3})', packet[4:-1])
    if not match:
        raise ValueError('expected HMA-1 device info with loader version')
    # Never include the device serial or MAC in the report.
    return match[1].decode('ascii'), int(match[2])


async def query(client):
    from devices.fc41d.transport import BASE
    service = client.services.get_service(BASE.format('ff00'))
    if service is None:
        raise ValueError('missing stock BLE service')
    tx = service.get_characteristic(BASE.format('ff01'))
    rx = service.get_characteristic(BASE.format('ff02'))
    if not tx or not rx or 'write' not in tx.properties or 'notify' not in rx.properties:
        raise ValueError('missing stock BLE characteristics')
    queue = asyncio.Queue()
    await client.start_notify(rx, lambda _, data: queue.put_nowait(bytes(data)))
    try:
        await client.write_gatt_char(tx, INFO, response=True)
        async def receive():
            while True:
                data = await queue.get()
                if data[2:4] == INFO[2:4]:
                    return parse_info(data)
        return await asyncio.wait_for(receive(), timeout=6)
    finally:
        await client.stop_notify(rx)


async def probe(address):
    from bleak import BleakClient
    from bleak.exc import BleakError
    try:
        async with BleakClient(address, timeout=12) as client:
            return await query(client)
    except (BleakError, asyncio.TimeoutError) as exc:
        raise ValueError('could not read stock BLE device info') from exc


def check(stock, *, address=None, readback=None):
    expected = VERSIONS.get(digest(stock))
    if expected is None:
        raise ValueError('supply the exact V230.7 or V232.2 stock build input')
    if (address is None) == (readback is None):
        raise ValueError('choose one source of installed loader evidence')
    result = dict(expected_version=expected, expected_sha256=digest(stock[:HEADER]))
    if address is not None:
        app, version = asyncio.run(probe(address))
        return dict(result, source='ble', application=app, reported_version=version,
                    status='unverified' if version == expected else 'version_mismatch')
    if len(readback) != HEADER:
        raise ValueError('expected a 28 KiB device readback starting at 0x08000000')
    return dict(result, source='readback', readback_sha256=digest(readback),
                status='match' if readback == stock[:HEADER] else 'loader_mismatch')
