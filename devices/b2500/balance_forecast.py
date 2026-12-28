"""HMA-1 read-only balance forecast and configurable cell spread notification."""
FIELDS = ('balance_host', 'balance_threshold_mv', 'balance_estimate', 'balance_alert')
DETAIL = ('balance_thermal', 'cell_low_mv', 'cell_high_mv', 'balance_count')


def configure(section_bytes, options):
    """Patch the alert level only. Leave the SH367309 balancing voltage intact."""
    if len(section_bytes) != 512 or section_bytes[-2:] != b'\xff\xff':
        raise ValueError('unexpected balance_forecast section')
    limit = options.get('balance_alert_mv', 50)
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError('balance_alert_mv requires an integer in 1..500 mV')
    return section_bytes[:-2] + limit.to_bytes(2, 'little')


def thermal_trial(image, seed=5):
    """Raise the simulated pack thermistor reading, then release the fault."""
    import json
    from datetime import datetime
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network
    from marsemu.periph.sh367309 import BALANCEH, BALANCEL
    from marsemu.plant.battery import LfpPack
    from . import clock, differential
    from core.bundles import digest

    pack = LfpPack(cells_n=14, capacity_ah=50, soc=.95)
    pack.cells[3].soc = 1
    net = Network(mqtt='offline', http='offline', sockets='offline')
    net.add_http_rule(r'^http://eu\.home\.arpa/app/neng/getDateInfoeu\.php\?clock=1$', 200,
                      clock.body(datetime(2026, 1, 1)))
    device = B2500(image, pack=pack, pv=[300, 300],
                   control_kwargs=dict(network=net, uid=bytes(range(12)), strict=True, strict_seed=seed))
    cpu, afe = device.control.machine, device.plant.afe
    samples, reports, writes = [], [], []

    def sensor(topic, payload):
        if topic.startswith('mf/') and topic.endswith('/13'):
            row = json.loads(payload)
            reports.append(dict(t=round(device.time, 3), fields=row[49:], effective=afe.balancing(),
                                spread=max(row[1:15])-min(row[1:15]), trips=sorted(afe.trips)))

    def write(reg, value):
        if reg in (BALANCEH, BALANCEL):
            writes.append([round(device.time, 3), reg, value])

    try:
        connect_house(device, House({'A': 400}))
        afe.write_hook = write
        device.control.on('mqtt_publish', sensor)
        for t in range(55):
            if t in (20, 39):
                device.plant.override('ntc1', 85 if t == 20 else None)
            device.run(1)
            state = (afe.balancing(), afe.fets(), sorted(afe.trips))
            if not samples or samples[-1][1:] != list(state):
                samples.append([t + 1, *state])
        return dict(image=digest(image), revision=differential.revision(), strict=cpu.strict, seed=seed,
                    ntc1_c={'20': 85, '39': None}, seconds=55, transitions=samples, reports=reports,
                    balance_writes=writes, resets=cpu.reset_count - 1, bad_crc=afe.bad_crc,
                    fault=str(cpu.fault) if cpu.fault else None, violations=cpu.violations())
    finally:
        device.close()


def thermal_issues(stock, candidate, alert_mv, detail=False):
    """Match strict-mode evidence and check the simulated over-temperature interlock."""
    from .profile.targets import TARGETS

    errors = []
    if not stock['revision'] or stock['image'] not in TARGETS or candidate['image'] in TARGETS:
        errors.append('expected matching HMA-1 stock and a distinct adaptive candidate')
    for key in ('revision', 'seed', 'ntc1_c', 'seconds'):
        if stock[key] != candidate[key]:
            errors.append(f'unpaired {key}')
    for label, run in (('stock', stock), ('candidate', candidate)):
        if (not run['strict'] or run['resets'] or run['fault'] or run['bad_crc']
                or run['balance_writes']):
            errors.append(f'{label} health or mask writes')
        hot = [row for row in run['transitions'] if row[3]]
        if not hot or any(mask or fets or set(trips) != {'OTC', 'OTD'} for _, mask, fets, trips in hot):
            errors.append(f'{label} temperature interlock')
        if not run['transitions'] or run['transitions'][-1][1:] != [8, 3, []]:
            errors.append(f'{label} recovery')
    if stock['transitions'] != candidate['transitions']:
        errors.append('different protection transitions')
    # Compare every diagnostic attribute except the exact execution time.
    # Decompression slightly shifts startup. Preserve both timestamps in evidence.
    def diagnostics(run):
        return [{k: v for k, v in row.items() if k != 't'} for row in run['violations']]

    if diagnostics(stock) != diagnostics(candidate):
        errors.append('different strict diagnostics')
    if any(not row.get('note') for row in candidate['violations']):
        errors.append('strict violation')
    reports = candidate['reports']
    if not any(r['trips'] for r in reports) or not any(r['t'] > 42 and not r['trips'] for r in reports):
        errors.append('no hot or recovered report')
    for report in reports:
        data = report['fields']
        if (len(data) != (10 if detail else 6) or data[0] != 0 or data[2:6] != [
                0, 3500, report['effective'], int(report['spread'] >= alert_mv)]):
            errors.append(f"balance forecast mismatch at {report['t']}")
        if detail and (len(data) != 10 or bool(data[6]) != bool(report['trips'])
                       or data[8] - data[7] != report['spread'] or data[9] != report['effective'].bit_count()):
            errors.append(f"balance details mismatch at {report['t']}")
    return errors


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    from .build import check, read_json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    folder = parser.parse_args().bundle
    stock_image, candidate_image = check(folder)
    options = read_json(folder / 'manifest.json')['options']
    baseline = thermal_trial(stock_image)
    patched = thermal_trial(candidate_image)
    failures = thermal_issues(baseline, patched, options['balance_alert_mv'], options.get('balance_detail'))
    print(json.dumps(dict(stock=baseline, candidate=patched, issues=failures), indent=2))
    if failures:
        raise SystemExit(1)
