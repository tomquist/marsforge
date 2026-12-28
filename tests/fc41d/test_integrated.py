"""Strict stock comparisons and live control round trips on the same MCU."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path

from devices.b2500 import differential as d, integrated, discovery
from tests.b2500.test_web_differential import measure
from tests.b2500.web_samples import compare_ticks
from . import test_web as web
from .web_peer import WebPeer


class Scenario:
    def __init__(self):
        self.configs = {}
        self.states = []
        self.actions = []
        self.retries = []
        self.issues = []

    def publish(self, topic, payload):
        if topic.startswith('homeassistant/'):
            self.configs[int(topic.split('/')[3])] = json.loads(payload)
        if topic.startswith('mf/') and topic.endswith('/1'):
            values = json.loads(payload)
            self.states.append([values[i] for i in [84, 8, 21, 82, 13]])

    def check(self, peer, started, state):
        path, key = web.REQUESTS[started]
        response = peer.response()
        body = response.read()
        valid = response.status == 200
        if path == '/':
            body = gzip.decompress(body)
            valid &= body == integrated.page() and web.KEY.encode() not in body
        elif key != web.KEY:
            valid = response.status == 401 and not body
        else:
            values = json.loads(body)
            valid &= len(values) == 26 and all(type(v) is int for v in values)
            valid &= all(abs(x-y)<100 for x,y in zip(values[7:21],state['cells_mv']))
            valid &= abs(values[1]-sum(values[7:21])) < 1000
        return dict(start=started, elapsed=round(state['t']-started,3), path=path,
                    status=response.status, valid=valid, body_sha256=sha256(body).hexdigest())

    def controls(self, device, radio):
        cpu = device.control.machine
        initial = cpu.flash_bytes()

        def request(path='/live', status=200, token=web.KEY):
            device.run(1.4)
            peer = WebPeer(radio)
            method = 'GET' if path == '/live' else 'POST'
            peer.send((f'{method} {path} HTTP/1.1\r\nHost: 192.168.1.50\r\n'
                       f'Authorization: Bearer {token}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n').encode())
            t = device.time
            device.run(8, until=lambda: peer.closed)
            response = peer.response()
            body = response.read()
            actual = json.loads(body)[21:] if body else []
            event = dict(path=path, status=response.status, settings=actual,
                         elapsed=round(device.time-t, 3))
            self.actions.append(event)
            print(event, flush=True)
            if response.status != status or (status != 200 and body):
                self.issues.append('unexpected response to '+path)
            return actual

        old = request()
        request('/set/2/1',401,'0'*32)
        request('/set/4/101',400)
        request('/set/5/1',400)
        if request() != old:
            self.issues.append('rejected request changed settings')
        target = old.copy()
        for i in [4,0,1,2,3]:
            target[i] = 80 if i == 4 else 1-old[i]
            if request(f'/set/{i}/{target[i]}') != target:
                self.issues.append(f'web readback {i}')
        count = len(self.states)
        device.run(16)
        if target not in self.states[count:]:
            self.issues.append('web writes absent from MQTT state')
        # Do not publish commands before the broker has received every
        # retained entity. Preserve startup coverage separately.
        self.initial_configs = sorted(self.configs)
        device.run(25, until=lambda: len(self.configs) == 52)
        if set(self.configs) != set(range(52)):
            self.issues.append('missing discovery entities')
        for i,value in enumerate(old):
            cfg = self.configs.get(30+i)
            if not cfg:
                continue
            ident = cfg['cmd_t'].split('/')[3]
            normalized = {k:v.replace(' ', ',', 1) if k in ('pl_on','pl_off','cmd_tpl') else v
                          for k,v in cfg.items()}
            discovery.check_control(normalized, ident, 30+i)
            cmd = (cfg['cmd_tpl'].replace('{{value|int}}',str(value)) if i==4 else
                   cfg['pl_on' if str(value)==cfg['stat_on'] else 'pl_off'])
            device.control.mqtt_inject(cfg['cmd_t'],cmd)
            device.run(2)
            target[i] = value
            observed = request()
            if observed != target:
                self.issues.append(f'MQTT readback {i}')
                # Replay only an unconfirmed idempotent setter once. Keep
                # the original failure even if the second attempt works.
                if len(observed)==5 and observed[i]!=value:
                    self.retries.append(i)
                    device.run(1)
                    device.control.mqtt_inject(cfg['cmd_t'],cmd)
                    device.run(2)
                    observed = request()
                    if observed != target:
                        self.issues.append(f'MQTT retry {i}')
                # Subsequent controls must not be blamed for an earlier
                # mismatch. Keep the failed transition in the evidence.
                if len(observed) == 5:
                    target = observed.copy()
        s = device.status()
        self.health = dict(time=s['t'], resets=s['resets'], fault=bool(s['last_fault']),
                           halted=s['halted'], trips=s['afe_trips'], crc=s['afe']['bad_crc'],
                           code_intact=initial[:integrated.LIMIT]==cpu.flash_bytes()[:integrated.LIMIT],
                           diagnostics=cpu.violations())
        if (s['resets'] or s['last_fault'] or s['halted'] or s['afe_trips'] or s['afe']['bad_crc']
                or not self.health['code_intact'] or
                any(z['kind']=='uart' or not z.get('note') for z in cpu.violations())):
            self.issues.append('control run health')


def exercise(stock, candidate, radio, baseline=None, idle=False):
    from devices.b2500.ota import package
    package(candidate, extended=True)
    if (len(stock) != integrated.BASE or len(candidate)!=integrated.LIMIT
            or candidate[:0x7000] != stock[:0x7000]):
        raise ValueError('invalid extended image or bootloader')
    if baseline:
        original = json.loads(baseline.read_text())
        if original['image'] != sha256(stock).hexdigest():
            raise ValueError('wrong stock trace')
    else:
        original = web.run(stock,radio)
    if idle:
        trial = web.run(candidate, radio)
        if trial['radio'] != original['radio'] or trial['marsemu'] != original['marsemu']:
            raise ValueError('baseline must match the installed radio and simulator')
        return dict(integrations=compare_ticks(original, trial, web.SECONDS),
                    comparison=d.compare_samples(original['samples'], trial['samples'], web.SECONDS, 100, 0),
                    stock=d.summary(original), candidate=d.summary(trial),
                    pins=d.pin_deltas(original['edges'], trial['edges']))
    scenario = Scenario()
    result = web.compare(original,web.run(candidate,radio,True,scenario))
    result['controls'] = vars(scenario)
    result['issues'].extend(scenario.issues)
    if result['issues']:
        result['status']='review'
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock',type=Path)
    parser.add_argument('candidate',type=Path)
    parser.add_argument('report',type=Path)
    parser.add_argument('--radio',type=Path)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--idle', action='store_true', help='repeat radio window without HTTP clients')
    args = parser.parse_args()
    if args.idle and not args.radio:
        parser.error('--idle requires --radio')
    stock, candidate = args.stock.read_bytes(), args.candidate.read_bytes()
    if args.radio:
        r = exercise(stock,candidate,args.radio.read_bytes(),args.baseline,args.idle)
    else:
        a,b = measure(stock), measure(candidate)
        ticks = compare_ticks(a,b,70)
        recipe = Path(__file__).resolve().parents[2]/'recipes/b2500/adaptive.json'
        r = d.analyze(a,b,70,100,50,0,json.loads(recipe.read_text()),d.revision())
        r['integrations']=ticks
        r['issues'].extend(ticks['differences'])
        if r['issues']:
            r['status']='review'
    args.report.write_text(json.dumps(r,indent=2)+'\n')
    issues = r.get('issues', r['integrations']['differences'])
    print(issues,flush=True)
    raise SystemExit(bool(issues))
