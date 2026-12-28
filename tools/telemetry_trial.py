"""Check both heatsink channels and nonzero host mask reports in strict Marsemu."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from devices.b2500 import build, differential, local_json
from devices.b2500.clock import body


def trial(bundle):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.periph.sh367309 import BALANCEH, BALANCEL
    from marsemu.plant.b2500 import heatsink_adc

    _, image = build.check(bundle)
    options = build.read_json(bundle/'manifest.json')['options']
    if not options.get('mqtt_discovery'):
        raise ValueError('requires periodic discovery')
    network = Network(mqtt='offline', http='offline', sockets='offline')
    network.fake_cloud = False
    network.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                          200, body(datetime(2026, 1, 1)))
    device = B2500(image, pv=[300, 300], heatsink_c=(20, 45),
                   control_kwargs=dict(network=network, uid=bytes(range(12)), strict=True, strict_seed=5))
    afe, cpu = device.plant.afe, device.control.machine
    original = afe._prepare_read
    writes, cells, electrical = [], [], []

    def fixture(reg, size):
        if reg == BALANCEH and size == 2:
            mask = 0x0108 if not cells else 0x2001
            afe.regs[BALANCEH:BALANCEL+1] = mask.to_bytes(2, 'big')
        original(reg, size)

    def write(reg, value):
        if reg in (BALANCEH, BALANCEL):
            writes.append([reg, value])

    def publish(topic, payload):
        if not topic.startswith('mf/'):
            return
        values = local_json.unpack(bytes(payload).decode())
        if topic.endswith('/13'):
            cells.append(values['bal'])
        if topic.endswith('/16'):
            electrical.append([values['ntc1'], values['ntc2']])

    try:
        connect_house(device, House({'A': 400}))
        afe._prepare_read, afe.write_hook = fixture, write
        device.control.on('mqtt_publish', publish)
        device.run(35 + 2 * options.get('mqtt_publish_interval_s', 10))
        expected = [heatsink_adc(t) for t in (20, 45)]
        if (cpu.fault or cpu.reset_count != 1 or not cpu.strict or afe.bad_crc or writes or afe.trips
                or any(not v['note'] for v in cpu.violations()) or cells[:2] != [0x0108, 0x2001]
                or any(m != 0x2001 for m in cells[1:]) or len(electrical) < 2
                or any(row != expected for row in electrical)):
            raise ValueError(f'telemetry or health mismatch: {cells}, {electrical}, {expected}, {writes}, {cpu.fault}')
        return dict(image=build.digest(image), revision=differential.revision(), strict=cpu.strict,
                    fixture_masks=[0x0108, 0x2001], reported_masks=cells, balance_writes=writes,
                    heatsink_c=[20, 45], expected_adc=expected, reported_adc=electrical,
                    violations=cpu.violations(), resets=cpu.reset_count-1, bad_crc=afe.bad_crc)
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    print(json.dumps(trial(parser.parse_args().bundle), indent=2))
