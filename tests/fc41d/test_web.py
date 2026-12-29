"""Strict, dual-processor B2500 web load comparison against unmodified stock."""
import gzip
import os
import unittest
import json
from hashlib import sha256
from pathlib import Path

from devices.b2500 import differential as d
from devices.b2500.profile.targets import TARGETS
from tests.b2500.web_samples import Integrations, compare_ticks
from .web_peer import WebPeer

SECONDS = 52
KEY = bytes(range(16)).hex()
REQUESTS = {28: ('/', None), 34: ('/live', KEY), 37: ('/live', '0'*32),
            40: ('/live', KEY), 43: ('/live', KEY), 46: ('/live', KEY)}


def run(image, radio_image, web=False, scenario=None, *, ac_trace=None):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    device = B2500(image, pv=[300, 300], control_kwargs=dict(
        strict=True, uid=bytes(range(12)), fc41d_firmware=radio_image,
        network=Network(http='offline', mqtt='offline', sockets='offline')))
    control = device.control
    cpu, radio = control.machine, control.fc41d
    topics, subscriptions, publications, edges, samples, polls, requests = [], [], [], [], [], [], []

    def subscribed(topic):
        topics.append(topic)
        subscriptions.append(round(device.time, 3))

    def published(topic, payload):
        if '/device/' in topic:
            publications.append([round(device.time, 3), len(payload)])

    def edge(pin, level):
        if pin in d.PINS:
            edges.append([round(cpu.clock.seconds, 6), pin, level])

    peer = None
    initial = cpu.flash_bytes()
    try:
        meter = connect_house(device, House({'A': 400}))
        if scenario:
            control.on('mqtt_publish', scenario.publish)
        control.on('mqtt_subscribe', subscribed)
        control.on('mqtt_publish', published)
        device.plant.gpiob.watchers.append(edge)
        aligned = Integrations()
        aligned.bind(device)

        def observe(row):
            if ac_trace is not None:
                ac_trace.append([cpu.clock.seconds, round(device.ac_power, 1)])
            aligned.observe(row)

        with d.observe_ticks(device.plant, observe) as rows:
            for tick in range(1, SECONDS * 10 + 1):
                device.run(.1)
                s = device.status()
                sample = dict(t=s['t'], soc=s['soc'], pack_v=s['pack_v'], ac_w=s['ac_w'],
                              i_a=s['i_a'], pv_w=round(sum(s['pv_w']), 2), trips=s['afe_trips'],
                              fets=s['fets'], balance=s['afe']['balance'], sp=cpu.reg('sp'),
                              ext=s.get('ext', []), cells=s['cells_mv'], dc_w=s['out_w'], inputs=s['pv_w'])
                if ac_trace is not None:
                    sample["index"] = len(ac_trace)
                d.annotate(sample, rows, 100)
                samples.append(sample)
                rows.clear()
                polls.extend([s['t']] * (meter.polls - len(polls)))
                if s['halted'] or s['last_fault'] or s['resets']:
                    break
                if tick == 490 and topics:
                    control.mqtt_inject(topics[0], 'cd=1')
                if web:
                    if peer and peer.closed:
                        requests.append((scenario.check if scenario else check)(peer, started, s))
                        peer = None
                    if tick / 10 in REQUESTS:
                        if peer:
                            raise TimeoutError(f'no close for HTTP request started at {started}s')
                        started = tick // 10
                        peer = request(radio, *REQUESTS[started])
                if tick % 100 == 0:
                    print(s['t'], len(polls), 'polls', len(requests), 'responses', flush=True)
            if not s["halted"]:
                aligned.finish(SECONDS)
        end = cpu.flash_bytes()
        result = dict(image=sha256(image).hexdigest(), radio=sha256(radio_image).hexdigest(),
                    marsemu=d.revision(), integrations=aligned.data(), samples=samples, edges=edges, polls=polls,
                    subscriptions=subscriptions, publications=publications,
                    connected=bool(radio.mqtt.get(0) and radio.mqtt[0].connected),
                    requests=requests, strict=cpu.strict, diagnostics=cpu.violations(),
                    code_intact=initial[:len(image)] == end[:len(image)],
                    changed_pages=[hex(i) for i in range(0, len(end), 2048)
                                   if initial[i:i+2048] != end[i:i+2048]],
                    flash_warnings=sorted(cpu.bus.get('FLASH')._warned), bad_crc=s['afe']['bad_crc'],
                    fault=bool(s['last_fault']), halted=bool(s['halted']), resets=s['resets'])
        if scenario:
            # Freeze the paired window before intentional setting changes.
            from copy import deepcopy
            result = deepcopy(result)
            scenario.controls(device, radio)
        return result
    finally:
        device.close()


def request(radio, path, key):
    peer = WebPeer(radio)
    auth = f'Authorization: Bearer {key}\r\n' if key else ''
    peer.send((f'GET {path} HTTP/1.1\r\nHost: 192.168.1.50\r\n{auth}'
               'Accept-Encoding: gzip\r\nConnection: close\r\n\r\n').encode('ascii'))
    return peer


def check(peer, started, state):
    path, key = REQUESTS[started]
    response = peer.response()
    body = response.read()
    encoded = response.getheader('Content-Encoding', '')
    if encoded.lower() == 'gzip':
        body = gzip.decompress(body)
    result = dict(start=started, elapsed=round(state['t'] - started, 3), path=path,
                  status=response.status, wire_bytes=len(peer.data), encoding=encoded,
                  body_sha256=sha256(body).hexdigest())
    if path == '/':
        page = Path(d.__file__).with_name('web.html').read_bytes()
        valid = encoded == 'gzip' and body == page and KEY.encode() not in body
    elif key != KEY:
        valid = response.status == 401 and not body.lstrip().startswith(b'[')
    else:
        values = json.loads(body)
        valid = (isinstance(values, list) and len(values) == 21 and all(type(v) is int for v in values)
                 and 0 <= values[0] <= 100 and 30000 <= values[1] <= 60000
                 and abs(values[1] - sum(values[7:])) < 1000
                 and all(abs(x - y) < 100 for x, y in zip(values[7:], state['cells_mv'])))
        result['values'] = values
    result['valid'] = valid and response.status == (401 if key and key != KEY else 200)
    print(result, flush=True)
    return result


def compare(stock, candidate):
    stock, candidate = stock.copy(), candidate.copy()
    aligned = compare_ticks(stock, candidate, SECONDS)
    issues = list(aligned["differences"])
    for field in ('marsemu', 'radio', 'changed_pages'):
        if stock[field] != candidate[field]:
            issues.append('mismatched ' + field)
    if stock['image'] not in TARGETS or stock['image'] == candidate['image'] or stock['requests']:
        issues.append('invalid baseline')
    cadence = {}
    for side, row in [('stock', stock), ('candidate', candidate)]:
        if not row['strict'] or any(not v.get('note') for v in row['diagnostics']):
            issues.append(side + ' strict diagnostics')
        if any(v['kind'] == 'uart' for v in row['diagnostics']):
            issues.append(side + ' UART diagnostics')
        if not row['code_intact'] or any(row[k] for k in ('resets', 'halted', 'fault', 'bad_crc', 'flash_warnings')):
            issues.append(side + ' MCU or AFE failure')
        if any(s['trips'] for s in row['samples']):
            issues.append(side + ' protection trip')
        if not (row['connected'] and row['subscriptions'] and
                any(t > 49 for t, _ in row['publications'])):
            issues.append(side + ' MQTT response missing')
        polls = row['polls']
        cadence[side] = dict(count=len(polls), max_gap_s=round(max(
            (b-a for a, b in zip(polls, polls[1:] + [SECONDS])), default=SECONDS), 3))
    # As in test_scheduler, allow a single poll at the window boundary and
    # a single sample of delay in the longest gap, including the final gap.
    if (not stock['polls'] or len(candidate['polls']) < len(stock['polls']) - 1
            or cadence['candidate']['max_gap_s'] > cadence['stock']['max_gap_s'] + .1):
        issues.append('meter cadence regression')
    if [r['start'] for r in candidate['requests'] if r['valid']] != list(REQUESTS):
        issues.append('HTTP verification failed')
    pins = d.pin_deltas(stock['edges'], candidate['edges'])
    if not all(pin['within'] for pin in pins.values()):
        issues.append('GPIO transition discrepancy')
    metrics = d.compare_samples(stock['samples'], candidate['samples'], SECONDS, 100, 0)
    issues.extend(metrics['differences'])
    return dict(status='review' if issues else 'pass', issues=issues, seconds=SECONDS, period_ms=100,
                stock=d.summary(stock), candidate=d.summary(candidate),
                integrations=aligned, meter=cadence, pins=pins, comparison=metrics)


class WebLoad(unittest.TestCase):
    def exercise(self, stock_name, candidate_name):
        names = (stock_name, candidate_name, 'FC41D_STOCK')
        if not all(os.getenv(name) for name in names):
            self.skipTest('requires ' + ', '.join(names))
        stock, candidate, radio = (Path(os.environ[name]).read_bytes() for name in names)
        self.assertEqual(stock[:0x7000], candidate[:0x7000])
        report = compare(run(stock, radio), run(candidate, radio, web=True))
        # The unmodified radios can lose UART bytes during stock energy
        # saves. Surface those in the report without excusing candidate loss.
        self.assertLessEqual(set(report['issues']),
                             {'stock UART diagnostics', 'stock missing or mistimed plant ticks'})

    def test_v230(self):
        self.exercise('B2500_V230', 'B2500_WEB_V230')

    def test_v232(self):
        self.exercise('B2500_STOCK', 'B2500_WEB_V232')


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mcu', type=Path)
    parser.add_argument('radio', type=Path)
    parser.add_argument('raw', type=Path)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    if bool(args.baseline) != bool(args.report):
        parser.error('specify --baseline and --report together')
    raw = run(args.mcu.read_bytes(), args.radio.read_bytes(), bool(args.baseline))
    args.raw.write_text(json.dumps(raw))
    if args.baseline:
        report = compare(json.loads(args.baseline.read_text()), raw)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(report['status'], report['issues'], report['meter'])
        if report['issues']:
            raise SystemExit(1)


if __name__ == '__main__':
    main()
