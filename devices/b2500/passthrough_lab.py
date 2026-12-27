"""Measure runtime routing flags and MCU outputs with an offline simulated CT."""
import argparse
import json
from pathlib import Path

from .passthrough import command

# stage, field, target, expected raw tc_dis, expected raw fktc
STEPS = (
    ("surplus", "surplus", "ON", 0, 0),
    ("converter", "fktc", "ON", 0, 1),
    ("restore-route", "fktc", "OFF", 0, 0),
    ("restore-surplus", "surplus", "OFF", 1, 0),
)


def simulate(path, soc, *, adaptive=True):
    from marsemu import B2500, House, configure_self_consumption, connect_house
    from marsemu.plant.battery import LfpPack
    from marsemu.fc41d.net import Network
    if soc not in (50, 100):
        raise ValueError("use 50 or 100% SOC")
    pack = LfpPack(cells_n=14, capacity_ah=50, soc=soc / 100)
    net = Network(mqtt="offline", http="offline", sockets="offline")
    device = B2500(Path(path).read_bytes(), pack=pack, pv=[300, 300], control_kwargs={"network": net})
    topics, reports = [], []
    house = House({"A": 200 if adaptive else 400})
    pins = device.plant.gpiob

    def receive(topic, raw):
        if topics and topic == topics[0].replace('/App/', '/device/') and b'fktc=' in raw:
            reports.append(dict(p.split('=', 1) for p in bytes(raw).decode().split(',')))

    def send(command):
        device.control.mqtt_inject(topics[0], command)

    def report(stage):
        reports.clear()
        send('cd=1')
        device.run(5, until=lambda: bool(reports))
        if not reports:
            raise ValueError('no runtime report')
        fields = "pe tc_dis fktc p1 p2 w1 w2 g1 g2"
        if adaptive:
            fields += " am lv sg"
        data = {k: int(reports[-1][k]) for k in fields.split()}
        if not adaptive:
            data['ac_w'] = round(device.ac_power, 1)
            print(json.dumps(data), flush=True)
            return data
        data.update(stage=stage, t=round(device.time, 2), ac_w=round(device.ac_power, 1),
                    grid_w=round(house.grid()['A'], 1), battery_a=round(pack.current_a, 2),
                    pins={f"PB{n}": int(pins.pin_out(n)) for n in (6, 7, 12, 13, 14, 15)},
                    polls=meter.polls)
        print(json.dumps(data), flush=True)
        return data

    try:
        meter = connect_house(device, house)
        device.control.on('mqtt_subscribe', topics.append)
        device.control.on('mqtt_publish', receive)
        if adaptive:
            configure_self_consumption(device)
        device.run(45, until=lambda: bool(topics))
        if not topics:
            raise ValueError('no MQTT subscription')
        device.run(38 if adaptive else 6)
        initial = report("initial")
        if (adaptive and not meter.polls) or initial["tc_dis"] != 1 or initial["fktc"] != 0:
            raise ValueError("unexpected adaptive setup")
        if not adaptive and initial["pe"] != soc:
            raise ValueError("unexpected charge level")
        intervals = (4, 10, 10) if adaptive else (8,)
        for stage, field, target, tc, fktc in STEPS:
            device.run(2)
            send(command(field, target))
            for interval in intervals:
                device.run(interval)
                data = report(stage)
                if (data["tc_dis"], data["fktc"]) != (tc, fktc):
                    raise ValueError("readback mismatch")
    finally:
        device.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--soc', type=int, choices=[50, 100], default=100)
    args = parser.parse_args()
    simulate(args.image, args.soc)
