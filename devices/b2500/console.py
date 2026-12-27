"""Interactive offline terminal for the B2500 MCU running in Marsemu."""
import argparse
import cmd
import json
from pathlib import Path

from .monitor import decode

QUERIES = {'runtime': 'cd=1', 'cells': 'cd=13', 'electrical': 'cd=16', 'diagnosis': 'cd=28'}


class Console(cmd.Cmd):
    prompt = 'b2500> '
    intro = 'Offline HMA-1. Type help to see commands. Simulated state is discarded on exit.'

    def __init__(self, device, house, topic):
        super().__init__()
        self.device = device
        self.house = house
        self.topic = topic
        self.latest = {}
        device.control.on('mqtt_publish', self.receive)

    def receive(self, topic, payload):
        if topic == self.topic.replace('/App/', '/device/'):
            try:
                group, values = decode(bytes(payload).decode('ascii'))
                self.latest[group] = values
            except ValueError:
                pass

    def emptyline(self):
        pass

    def do_read(self, group):
        """read runtime|cells|electrical|diagnosis — poll the actual MCU."""
        if group not in QUERIES:
            print('Choose', ', '.join(QUERIES))
            return
        self.latest.pop(group, None)
        self.device.control.mqtt_inject(self.topic, QUERIES[group])
        self.device.run(6)
        print(json.dumps(self.latest.get(group, 'No reply'), indent=2))

    def do_plant(self, arg):
        """plant — show the simulated battery, grid and balancing registers."""
        from marsemu.periph.sh367309 import BALANCEH, BALANCEL
        regs = self.device.plant.afe.regs
        print(json.dumps(dict(time=round(self.device.time, 2), soc=self.device.status()['soc'],
                              ac_w=round(self.device.ac_power, 1), grid_w=round(self.house.grid()['A'], 1),
                              balance_mask=hex(regs[BALANCEH] << 8 | regs[BALANCEL]))))

    def do_step(self, arg):
        """step SECONDS LOAD_W PV1_W PV2_W — advance an offline scenario."""
        try:
            seconds, load, pv1, pv2 = map(int, arg.split())
            if not (1 <= seconds <= 300 and 0 <= load <= 5000 and min(pv1,pv2) >= 0 and max(pv1,pv2) <= 500):
                raise ValueError
        except ValueError:
            print('Use 1..300 seconds, 0..5000 W load, 0..500 W per PV input')
            return
        self.house.loads['A'] = load
        self.device.set_pv([pv1,pv2])
        self.device.run(seconds)
        self.do_plant('')

    def do_passthrough(self, arg):
        """passthrough on|off — set simulated full-battery behavior and request readback."""
        if arg not in ('on','off'):
            print('Choose on or off')
            return
        self.device.control.mqtt_inject(self.topic, 'cd=38,fktc=' + str(int(arg == 'on')))
        self.device.run(4)
        self.do_read('runtime')
        if self.latest.get('runtime', {}).get('fktc') != arg.upper():
            print('Setting unconfirmed')

    def do_quit(self, arg):
        """quit — discard the simulation."""
        return True

    do_EOF = do_quit


def main():
    from marsemu import B2500, House, connect_house
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    args = parser.parse_args()
    battery = B2500(str(args.image), pv=[300, 300])
    try:
        house = House({'A': 400})
        connect_house(battery, house)
        topics = []
        battery.control.on('mqtt_subscribe', topics.append)
        battery.run(40, until=lambda: bool(topics))
        if not topics:
            parser.error('no command subscription')
        battery.run(6)
        Console(battery, house, topics[0]).cmdloop()
    finally:
        battery.close()


if __name__ == '__main__':
    main()
