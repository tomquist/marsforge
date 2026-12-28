"""Independent comparison on actual plant integration boundaries."""
from devices.b2500 import differential as d


class Integrations:
    def __init__(self):
        self.rows = []
        self.samples = []
        self.peak_us = 0

    def bind(self, device):
        self.device = device
        return self.observe

    def observe(self, row):
        self.rows.append(row)
        cpu = self.device.control.machine
        expected = len(self.samples) * .1 + len(self.rows) * .01
        self.peak_us = max(self.peak_us, abs(cpu.clock.seconds - expected) * 1e6)
        if len(self.rows) == 10:
            s = self.device.status()
            sample = dict(t=round(cpu.clock.seconds, 3), soc=s['soc'], pack_v=s['pack_v'],
                          ac_w=s['ac_w'], i_a=s['i_a'], pv_w=round(sum(s['pv_w']), 2),
                          trips=s['afe_trips'], fets=s['fets'], balance=s['afe']['balance'],
                          sp=cpu.reg('sp'), ext=s.get('ext', []), cells=s['cells_mv'],
                          dc_w=s['out_w'], inputs=s['pv_w'])
            d.annotate(sample, self.rows, 100)
            self.samples.append(sample)
            self.rows.clear()

    def finish(self, seconds):
        # Catch a final event just beyond the host's deadline. No extrapolation.
        if len(self.samples) < seconds * 10:
            self.device.run(.001)

    def data(self):
        return dict(samples=self.samples, peak_us=round(self.peak_us, 4), partial=len(self.rows))


def compare_ticks(stock, candidate, seconds):
    a, b = stock.pop('integrations'), candidate.pop('integrations')
    result = d.compare_samples(a['samples'], b['samples'], seconds, 100, 0)
    for name, run in (('stock', a), ('candidate', b)):
        result[name + '_peak_us'] = run['peak_us']
        if run['partial'] or run['peak_us'] >= 500:
            result['differences'][name + ' integration timing'] = 1
    return result
