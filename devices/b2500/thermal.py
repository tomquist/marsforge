"""Marsemu test for two independent V232 heatsink channels."""
import argparse
from pathlib import Path
from .local_json import as_pairs


def simulate(image):
    from marsemu import B2500, House, connect_house
    from marsemu.plant.b2500 import heatsink_adc
    device = B2500(str(image), pv=[300, 300])
    readings = []
    topics = []
    try:
        connect_house(device, House({'A': 400}))
        # The default plant gives both NTCs the same temperature. Supply
        # asymmetric inputs at the ADC, upstream of the firmware DMA.
        refresh = device.plant._refresh_adc
        temperatures = [22, 38]

        def sample():
            refresh()
            for ch, temp in zip((8, 9), temperatures):
                device.plant.adc['ADC2', ch] = heatsink_adc(temp)

        def receive(topic, raw):
            if topics and topic == topics[0].replace('/App/', '/device/') and (b'bv=' in raw or raw.startswith(b'[16,')):
                readings.append(bytes(raw).decode('ascii'))

        device.plant._refresh_adc = sample
        device.control.on('mqtt_subscribe', topics.append)
        device.control.on('mqtt_publish', receive)
        device.run(40, until=lambda: bool(topics))
        if not topics:
            raise ValueError('no subscription')
        for _ in range(2):
            device.run(6)
            readings.clear()
            device.control.mqtt_inject(topics[0], 'cd=16')
            device.run(5, until=lambda: bool(readings))
            if not readings:
                raise ValueError('missing electrical reply')
            print(readings[0], flush=True)
            data = dict(pair.split('=', 1) for pair in as_pairs(readings[0]).split(','))
            if [int(data.get(k, -1)) for k in ('ntc1', 'ntc2')] != list(map(heatsink_adc, temperatures)):
                raise ValueError('heatsink ADC channel mismatch')
            temperatures.reverse()
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    simulate(parser.parse_args().image)
