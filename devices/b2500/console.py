"""Interactive offline terminal for the B2500 MCU running in Marsemu."""
import argparse
from collections import deque
import cmd
import json
from pathlib import Path

from .balance_history import BalanceHistory
from .monitor import decode

QUERIES = {'runtime': 'cd=1', 'cells': 'cd=13', 'electrical': 'cd=16', 'diagnosis': 'cd=28'}


class Console(cmd.Cmd):
    prompt = 'b2500> '
    intro = 'Offline HMA-1. Type help to see commands. Simulated state is discarded on exit.'

    def __init__(self, device, house, topic, period=10):
        super().__init__()
        self.device = device
        self.house = house
        self.topic = topic
        self.balance = BalanceHistory(period)
        self.latest = {}
        self.telemetry = {}
        self.history = deque(maxlen=144)
        self.alerts = deque(maxlen=32)
        self.flags = {}
        parts = topic.split('/')
        self.prefix = f'mf/{parts[3]}/' if len(parts) == 5 else None
        device.control.on('mqtt_publish', self.receive)

    def receive(self, topic, payload):
        if self.prefix and topic.startswith(self.prefix):
            t = round(self.device.time, 3)
            cell_topic = topic == self.prefix + '13'
            try:
                group, values = decode(bytes(payload).decode('ascii'))
                if cell_topic:
                    model = self.device.plant.afe.balancing()
                    self.balance.record(t, values if group == 'cells' else {}, model)
                self.telemetry[group] = dict(time=t, values=values)
                if group == 'cells' and all(f'a{i:x}' in values for i in range(14)):
                    cells = [values[f'a{i:x}'] for i in range(14)]
                    self.history.append(dict(time=t, low_cell=cells.index(min(cells))+1,
                                             high_cell=cells.index(max(cells))+1,
                                             spread_mv=max(cells)-min(cells),
                                             estimated_mask=values.get('balance_estimate')))
                for key in ('tc', 'tf', 'lmf', 'balance_alert'):
                    if key in values and self.flags.get(key) != values[key]:
                        self.flags[key] = values[key]
                        self.alerts.append(dict(time=t, field=key, state=values[key]))
            except ValueError:
                if cell_topic:
                    self.balance.record(t, {})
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

    def do_status(self, arg):
        """status — inspect autonomous reports and strict-mode findings without polling."""
        cpu = self.device.control.machine
        print(json.dumps(dict(telemetry=self.telemetry, resets=cpu.reset_count - 1,
                              violations=cpu.violations() if getattr(cpu, 'strict', False) else None),
                         indent=2))

    def do_history(self, arg):
        """history — show up to 144 observed cell reports and 32 alarm state changes."""
        print(json.dumps(dict(cells=list(self.history), events=list(self.alerts)), indent=2))

    def do_balance(self, arg):
        """balance — estimate per-cell eligibility time and compare with the simulator."""
        print(json.dumps(self.balance.report(round(self.device.time, 3)), indent=2))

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
    parser.add_argument('--strict', action='store_true', help='enable strict chip checks')
    parser.add_argument('--period', type=int, default=10, choices=range(10, 31),
                        help='expected cell report period in seconds for gap detection')
    parser.add_argument('--uneven-pack', action='store_true',
                        help='simulate a 95%% charged pack with cell 4 at 100%%')
    args = parser.parse_args()
    settings = {}
    if args.uneven_pack:
        from marsemu.plant.battery import LfpPack
        pack = LfpPack(cells_n=14, capacity_ah=50, soc=.95)
        pack.cells[3].soc = 1
        settings['pack'] = pack
    battery = B2500(args.image.read_bytes(), pv=[300, 300],
                     control_kwargs={'strict': True} if args.strict else {}, **settings)
    try:
        house = House({'A': 400})
        connect_house(battery, house)
        topics = []
        battery.control.on('mqtt_subscribe', topics.append)
        battery.run(40, until=lambda: bool(topics))
        if not topics:
            parser.error('no command subscription')
        console = Console(battery, house, topics[0], args.period)
        battery.run(6)
        console.cmdloop()
    finally:
        battery.close()


if __name__ == '__main__':
    main()
