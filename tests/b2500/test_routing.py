"""Check the exact Thumb objects, including policy inputs that are slow to reach in a pack."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from devices.b2500 import build, guide, preflight, programmer, routing
from devices.b2500.profile.targets import BASIC, LOCAL


class Power(unittest.TestCase):
    def test_settings(self):
        self.assertEqual(routing.command(), 'cd=91,p=0000000')
        self.assertEqual(routing.command('direct', True, True, 20, 80), 'cd=91,p=2112080')
        self.assertEqual(routing.command('off', False, True, 98), 'cd=91,p=1019800')
        for options in [dict(soc_min=-1), dict(soc_max=101), dict(soc_min=99),
                        dict(soc_max=1), dict(soc_min=30, soc_max=31), dict(soc_max=True),
                        dict(soc_min=0.1), dict(inhibit_charge=1), dict(inhibit_discharge=False),
                        dict(passthrough='always'), dict(power_controls=True, mqtt_host='cloud.example')]:
            with self.subTest(options=options), self.assertRaises(ValueError):
                routing.settings(options)

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both stock files')
    def test_rebuild_and_export(self):
        for name in ('B2500_STOCK','B2500_V230'):
            stock = Path(os.environ[name]).read_bytes()
            groups = guide.catalogue(stock)[1]
            _, options = guide.resolve(groups, ['power-controls','reserve','ceiling','passthrough'],
                                       dict(passthrough='direct'))
            self.assertEqual(options['mqtt_host'], 'mqtt.home.arpa')
            self.assertEqual(preflight.classify(options), 'emulator_only')
            everything = [k for group in groups.values() for k in group]
            all_options = guide.resolve(groups, everything, {})[1]
            self.assertEqual(len(build.build(stock, all_options)[0]), len(stock))
            patched, manifest = build.build(stock, options)
            self.assertEqual(len(patched),len(stock))
            preflight._inspect(stock, patched, manifest)
            with tempfile.TemporaryDirectory() as work:
                bundle = Path(work)/'test'
                build.save(bundle, stock, patched, manifest)
                self.assertEqual(build.check(bundle),(stock, patched))
                with self.assertRaisesRegex(ValueError, 'power routing'):
                    programmer.prepare(bundle, stock + bytes(65536))

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both stock files')
    def test_native(self):
        try:
            from marsemu import B2500
            from marsemu.fc41d.net import Network
        except ImportError:
            self.skipTest('requires Marsemu')
        for target, name in [(BASIC,'B2500_V230'), (LOCAL,'B2500_STOCK')]:
            stock = Path(os.environ[name]).read_bytes()
            options = dict(mqtt_host='mqtt.test', power_controls=True, soc_min=20, soc_max=80)
            if target is LOCAL:
                # The live grid and power extensions share the same command hook.
                _, combined = guide.resolve(guide.catalogue(stock)[1], ['live', 'power-controls'], {})
                options.update(combined)
            image = build.build(stock, options)[0]
            net = Network(mqtt='offline', http='offline', sockets='offline')
            device = B2500(image, control_kwargs=dict(strict=True,strict_seed=42,network=net))
            try:
                self.exercise(device.control.machine, target, options)
            finally:
                device.close()

    def exercise(self, m, target, options):
        self.assertTrue(m.strict)
        base = 0x0802d0f4 if target is BASIC else 0x0802d3a0
        delta = 12 if target is BASIC else 0
        cfg, soc = 0x20008aa3-delta, 0x2000ac42-delta
        state, buf = 0x20014000, 0x20014100
        path = routing.NATIVE/'objects'/target.binding.name/'routing.json'
        offsets = json.loads(path.read_text())['offsets']
        m.add_code_hook(0x08007800, lambda machine: machine.stop('returned'))
        m.write(cfg, bytes(160))

        def call(name, *args):
            for i,arg in enumerate(args):
                m.set_reg('r'+str(i),arg)
            m.set_reg('lr',0x08007801)
            m.set_reg('pc',(base+offsets[name])|1)
            self.assertEqual(m.run(cycles=10000),'returned')
            return m.reg('r0')

        def inject(text, length=None):
            m.write(0x20007d20-delta,(length or len(text)).to_bytes(2,'little'))
            m.write(buf,text[3:].encode()+b'"\r\n\0')
            return call('command',buf)

        call('initialize',buf,112)
        self.assertEqual(bytes(m.read(state,7)), routing.settings(options)[:7])
        # Walk both ways, including the two-point restart bands and unavailable SOC.
        for value, expected in [(40,0),(20,2),(21,2),(22,0),(79,0),(80,1),(79,1),(78,0),
                                (65535,3),(50,0),(0,2),(100,1)]:
            m.write(soc,value.to_bytes(2,'little'))
            call('dispatch')
            self.assertEqual(m.read(state,1)[0],expected)
        before = m.read(state,7)
        for text in ['cd=91,p=2002080x','cd=91,p=200208','cd=91,p=2x02080',
                     'cd=91,p=3002080','cd=91,p=2007979','cd=91,p=2008079',
                     'cd=91,p=2202080','cd=91,p=2022080','cd=91,p=2000001']:
            self.assertEqual(inject(text),91)
            self.assertEqual(m.read(state,7),before)
        self.assertEqual(inject('cd=91,p=2112080',14),91)
        self.assertEqual(m.read(state,7),before)
        self.assertEqual(inject('cd=31,touchuan_disa=0'),31)
        if options.get('live_grid'):
            session = 0x2000e3a8
            m.write(session, bytes(4))
            self.assertEqual(inject('cd=90,i=42'), 90)
            self.assertEqual(m.read(session, 1)[0], 42)
            self.assertEqual(m.read(state, 7), before)
        m.write(soc,b'\x23\0')
        for mode, expected in [('auto',35),('off',0),('direct',100)]:
            for charge in (False,True):
                for discharge in (False,True):
                    inject(routing.command(mode,charge,discharge))
                    call('dispatch')
                    self.assertEqual(m.read(state,1)[0],charge+2*discharge+4*(mode=='off'))
                    self.assertEqual(call('retain',soc-83),expected)
                    self.assertEqual(m.read(soc,2),b'\x23\0')
        for guard in (110,128):
            m.write(cfg+guard,b'\1')
            call('dispatch')
            self.assertEqual(call('retain',soc-83),0)
            m.write(cfg+guard,b'\0')
        # Exercise vetoes at the actual driver entry, independent of the
        # normal scheduler. The other route must be off before enabling.
        m.bus.get('RCC').write32(0x18, 8)
        gb = m.bus.get('GPIOB')
        gb.write32(0, 0x33333333)
        gb.write32(4, 0x33333333)
        for mask, blocked in ((0, set()), (1, {'pv'}), (2, {'output'}), (4, {'direct'})):
            m.write(state, bytes([mask]))
            for driver, pins in (('pv', (6, 7)), ('output', (15, 14)), ('direct', (13, 12))):
                for leg, pin in enumerate(pins):
                    for overlap in (False, True):
                        other = (0xc0c0 if driver == 'direct' else 0x3000) if overlap else 0
                        gb.write32(12, other)
                        call(driver, leg, 1)
                        expected = 0 if overlap or driver in blocked else 1 << pin
                        self.assertEqual(gb.regs[12], other | expected)
                        call(driver, leg, 0)
                        self.assertEqual(gb.regs[12], other)
        call('initialize',buf,112)
        self.assertEqual(bytes(m.read(state,7)),routing.settings(options)[:7])
        self.assertFalse(m.violations())

    @unittest.skipUnless(os.getenv('B2500_V230') and os.getenv('B2500_STOCK'), 'both stock files')
    def test_stock_sequence(self):
        """Replay the stock timer dispatch with controlled RAM inputs in strict mode."""
        try:
            from marsemu import B2500
            from marsemu.fc41d.net import Network
        except ImportError:
            self.skipTest('requires Marsemu')
        for basic, name in [(True, 'B2500_V230'), (False, 'B2500_STOCK')]:
            stock = Path(os.environ[name]).read_bytes()
            for mode in ('stock', 'auto', 'direct', 'off'):
                options = dict(passthrough=mode)
                image = stock if mode == 'stock' else build.build(stock, options)[0]
                net = Network(mqtt='offline', http='offline', sockets='offline')
                device = B2500(image, control_kwargs=dict(strict=True, strict_seed=42, network=net))
                try:
                    end = 0x0801ef6e if basic else 0x0801f244
                    m = device.control.machine
                    m.add_code_hook(end, lambda cpu: cpu.stop('dispatch'))
                    for full in (False, True):
                        with self.subTest(basic=basic, mode=mode, full=full):
                            self.sequence(m, basic, mode, full)
                    if mode in ('stock', 'direct'):
                        for voltage in (9000, 61000):
                            self.sequence(m, basic, mode, mode == 'stock', voltage=voltage)
                finally:
                    device.close()

    def sequence(self, m, basic, mode, full, voltage=35000):
        # Feed the control block its inputs directly. No assumptions about
        # physical wiring or AC power follow from these GPIO observations.
        delta = 12 if basic else 0
        cfg, pack, pv = 0x20008aa3-delta, 0x2000abef-delta, 0x2000d43b-delta
        entry = 0x0801e264 if basic else 0x0801e530
        m.bus.get('RCC').write32(0x18, 8)
        gb = m.bus.get('GPIOB')
        gb.write32(4, 0x33333333)
        gb.write32(12, 0xc0c0)
        m.write(0x20007800, bytes(0x8000))
        if mode != 'stock':
            m.write(0x20014000, routing.settings(dict(passthrough=mode)))
        m.write(cfg+12, bytes([4]))  # timed output, surplus permitted, both channels
        m.write(pack+1, bytes([8 if full else 0]))
        m.write(pack+83, bytes([100 if full else 35]))
        for offset in (50,122):
            m.write(pv+offset,voltage.to_bytes(4,'little'))
        trace = []
        ticks = (1, 10000, 10001, 10002, 40001, 40002) if voltage == 35000 else (1, 10001, 10002, 13003)
        for tick in ticks:
            m.write(0x20007872, tick.to_bytes(2, 'little'))
            m.set_reg('pc', entry | 1)
            self.assertEqual(m.run(cycles=30000), 'dispatch')
            trace.append((m.read(cfg+12,1)[0], gb.regs[12]))
        if voltage != 35000:
            self.assertEqual(trace[-1], (3, 0))
            self.assertFalse(m.violations())
            return
        eligible = mode == 'direct' or (full and mode != 'off')
        self.assertEqual(trace, [(4,0xc0c0)]*2 + [(1,0)]*3 + [(2,0x3000)]
                         if eligible else [(4,0xc0c0)]*6)
        self.assertEqual(m.read(pack+83,1)[0], 100 if full else 35)
        self.assertFalse(m.violations())
