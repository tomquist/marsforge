"""Run the actual Quectel radio firmware in Marsemu, with a host-side MCU relay."""
from hashlib import sha256
from .stream import Plan, Relay, frames

SERVICE = (b'AT+QBLEINIT=2', b'AT+QBLENAME=MF_FC41D', b'AT+QBLEGATTSSRV=ff00',
           b'AT+QBLEGATTSCHAR=ff01', b'AT+QBLEGATTSCHAR=ff02', b'AT+QBLEADVSTART')


class Radio:
    name = 'MF_FC41D'

    def __init__(self, package):
        from marsemu.core.machine import Machine
        from marsemu.fc41d.firmware import Fc41dFirmware
        from marsemu.fc41d.module import Fc41dConfig
        from marsemu.fc41d.net import Network
        from marsemu.periph import n32g45x
        self.cpu = Machine()
        n32g45x.build(self.cpu)
        self.rx = bytearray()
        self.notifications = []
        net = Network(mqtt='offline', http='offline', sockets='offline')
        net.fake_cloud = False
        self.module = Fc41dFirmware(self.cpu, net, Fc41dConfig(wifi_provisioned=False), package)
        self.module.attach(self)
        self.module.on('ble_notify', lambda uuid, payload: self.notifications.append((uuid, bytes(payload))))
        self.module.power_on()
        self.wait(lambda: b'ready' in self.rx, 15)
        self.advance(.5)

    def inject(self, data):
        self.rx.extend(data)

    def advance(self, seconds):
        self.cpu.advance(seconds)

    def wait(self, done, timeout):
        end = self.cpu.clock.seconds + timeout
        while not done():
            if self.cpu.clock.seconds >= end:
                raise TimeoutError('no expected radio response')
            self.advance(.001)

    def command(self, data, expected, timeout):
        self.rx.clear()
        self.module.on_tx(data)
        self.wait(lambda: expected in self.rx or b'ERROR' in self.rx or b'+QFOTASTA:timeout' in self.rx, timeout)
        if expected not in self.rx:
            raise ValueError('radio rejected transfer')


def simulate(stock, image, chunk=384, progress=None):
    from marsemu.fc41d.firmware import load_image
    if not 20 <= chunk <= 509:
        raise ValueError('invalid ATT payload')
    plan = Plan.from_image(image)
    target = load_image(image)
    radio = Radio(stock)
    for line in SERVICE:
        radio.command(line + b'\r\n', b'OK\r\n', 10)
    relay = Relay(plan, radio.command)
    relay.initialize()
    module = radio.module
    radio.wait(lambda: module.ble_adv, 10)
    module.ble_connect()
    radio.wait(lambda: module.ble_settled, 10)
    radio.advance(.25)
    writes = 0
    for frame, ack in frames(image):
        radio.rx.clear()
        radio.notifications.clear()
        for start in range(0, len(frame), chunk):
            module.ble_write(frame[start:start+chunk], 'ff01')
            writes += 1
            radio.advance(max(.03, chunk / 11000))
        radio.wait(lambda: len(radio.rx) >= relay.frame_size, 5)
        relay.accept(bytes(radio.rx))
        radio.wait(lambda: bool(radio.notifications), 3)
        if radio.notifications != [('ff02', ack)]:
            raise ValueError('missing or incorrect block acknowledgement')
        if progress:
            progress(relay.offset, plan.size)
    relay.finish()
    radio.wait(lambda: module.chip.updated is not None, 60)
    if module.chip.updated != target:
        raise ValueError('bootloader did not install the requested image')
    return dict(stock_sha256=sha256(stock).hexdigest(), ota_sha256=plan.digest,
                bytes=plan.size, blocks=len(plan.blocks), ble_writes=writes,
                installed=True, wifi_provisioned=False, seconds=round(radio.cpu.clock.seconds, 3))
