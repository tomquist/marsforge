"""Isolate strict UART notes during periodic accounting writes."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from devices.b2500 import build
from devices.b2500.clock import body


def run(stock, packed, recipe=None):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network

    options = build.read_json(recipe or Path(__file__).parents[1]/'recipes/b2500/controls.json')
    if packed:
        options['reclaim_flash'] = True
    image, _ = build.build(stock, options)
    net = Network(mqtt='offline', http='offline', sockets='offline')
    net.fake_cloud = False
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$',
                      200, body(datetime(2026, 1, 1)))
    device = B2500(image, pv=[300, 300],
                   control_kwargs={'network': net, 'uid': bytes(range(12)), 'strict': True})
    try:
        connect_house(device, House({'A': 400}))
        flash = device.control.machine.bus.get('FLASH')
        original = flash._erase
        erases = []

        def observe(addr, size):
            erases.append([round(device.time, 6), hex(addr), size])
            return original(addr, size)

        flash._erase = observe
        device.run(75)
        machine = device.control.machine
        if not machine.strict or machine.fault or machine.reset_count != 1:
            raise RuntimeError('invalid strict trial')
        return dict(erases=erases, image=build.digest(image), violations=machine.violations(),
                    resets=machine.reset_count-1)
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--recipe', type=Path)
    mode.add_argument('--packed', action='store_true')
    args = parser.parse_args()
    print(json.dumps(run(args.stock.read_bytes(), args.packed, args.recipe), indent=2))
