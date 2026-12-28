"""Pinned MCU relay protocol. Each block authenticates the next wire frame."""
from hashlib import sha256
from struct import pack

from .stream import Plan

BLOCK = 1536


def write_interval(chunk):
    # Allow for UART serialization at 115200 baud plus radio processing.
    return max(.04, chunk / 10000)


def chain(image):
    Plan.from_image(image)
    digest = bytes(32)
    result = []
    for pos in reversed(range(0, len(image), BLOCK)):
        data = image[pos:pos+BLOCK]
        frame = pack('<4sII', b'MFQ2', pos, len(image)) + data + digest
        digest = sha256(frame).digest()
        result.append((frame, pack('<4sI', b'MFQ2', pos + len(data))))
    return digest, result[::-1]


def simulate(mcu, stock, image, chunk=396, progress=None, *, activation=None):
    """Drive only the BLE central. Both UART endpoints execute firmware."""
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.firmware import load_image
    from marsemu.fc41d.module import Fc41dConfig
    from marsemu.fc41d.net import Network
    from devices.b2500.differential import revision

    if not 20 <= chunk <= 509:
        raise ValueError('invalid ATT payload')
    target = load_image(image)
    _, blocks = chain(image)
    device = B2500(mcu, pv=[300, 300], control_kwargs=dict(
        strict=True, uid=bytes(range(12)), network=Network(http='offline', mqtt='offline', sockets='offline'),
        fc41d=Fc41dConfig(wifi_provisioned=False), fc41d_firmware=stock))
    control = device.control
    cpu, radio, afe = control.machine, control.fc41d, device.plant.afe
    replies = []
    writes = 0
    transitions = []
    submitted = None

    def connect(maintenance):
        def ready():
            return radio.ble_adv and (radio.ble_name == 'MF_B2500' if maintenance
                                      else radio.ble_name.startswith('HM_B2500_'))
        # A reboot may consume the final OK. Allow the MCU phase timeout,
        # drain delay and stock restart to complete after installation.
        device.run(100 if len(transitions) == 2 else 45, until=ready)
        if not ready():
            raise TimeoutError(f'no expected BLE advertisement after {transitions}')
        transitions.append((round(device.time, 3), radio.ble_name))
        device.run(.95 if maintenance else 2.4)
        control.ble_connect()
        device.run(5, until=lambda: radio.ble_settled)
        device.run(.25 if maintenance else 1.0)
        if not radio.ble_settled:
            raise TimeoutError('BLE did not connect')

    def query():
        replies.clear()
        control.ble_write(bytes.fromhex('730623040153'))
        device.run(4, until=lambda: any(p[2:4] == b'\x23\x04' for _, p in replies))
        for uuid, packet in replies:
            if uuid == 'ff02' and packet[2:4] == b'\x23\x04' and b'type=' in packet:
                return packet

    def info():
        for _ in range(3):
            packet = query()
            if packet:
                return packet
        raise ValueError(f'no stock BLE device info after {transitions}')

    try:
        connect_house(device, House({'A': 400}))
        control.on('ble_notify', lambda uuid, payload: replies.append((uuid, bytes(payload))))
        if activation is not None:
            from devices.b2500.relay import trigger
            connect(False)
            before = info()
            device.run(.5)
            request = trigger(activation)
            for i in range(0, len(request), 20):
                control.ble_write(request[i:i+20])
                device.run(.06)
        connect(True)
        for index, (frame, ack) in enumerate(blocks):
            replies.clear()
            for start in range(0, len(frame), chunk):
                control.ble_write(frame[start:start+chunk])
                writes += 1
                device.run(write_interval(chunk))
            device.run(3, until=lambda: bool(replies))
            if replies != [('ff02', ack)]:
                raise ValueError(f'wrong or missing FF02 acknowledgement for block {index}')
            if progress:
                progress(int.from_bytes(ack[4:], 'little'), len(image))
        submitted = device.time
        device.run(60, until=lambda: radio.chip.updated is not None)
        if radio.chip.updated != target:
            raise ValueError('bootloader did not install the requested image')
        if activation is not None:
            connect(False)
            after = info()
            if transitions[-1][0] - submitted > 40:
                raise ValueError('normal BLE returned only after the submission timeout')
            if transitions[0][1] != transitions[-1][1]:
                raise ValueError('normal BLE name changed')
        notes = cpu.violations()
        if (not cpu.strict or cpu.fault or cpu.reset_count != 1 or afe.bad_crc or afe.trips
                or any(not item.get('note') for item in notes)):
            raise ValueError(f'strict MCU health check failed: {cpu.fault}, {cpu.reset_count}, '
                             f'{afe.bad_crc}, {afe.trips}, {notes}')
        return dict(marsemu=revision(), strict=cpu.strict, mcu_sha256=sha256(mcu).hexdigest(),
                    radio_sha256=sha256(stock).hexdigest(), ota_sha256=sha256(image).hexdigest(),
                    installed=True, advertisements=transitions,
                    staged_seconds=round(submitted, 3),
                    info_sizes=[len(before), len(after)] if activation is not None else [],
                    bytes=len(image), blocks=len(blocks), ble_writes=writes,
                    seconds=round(device.time, 3), resets=cpu.reset_count - 1, notes=notes,
                    bad_crc=afe.bad_crc, trips=sorted(afe.trips))
    finally:
        device.close()
