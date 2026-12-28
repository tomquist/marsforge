"""Offline stock/candidate comparison with the Marsemu B2500 plant."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import re

from .build import build, digest, read_json
from .monitor import decode
from .discovery import observation_seconds


def boot(image, options, strict=False, seconds=None, firmware='V232.2', *,
         uid=bytes(range(12)), strict_seed=None):
    from marsemu import B2500, House, connect_house
    from marsemu.fc41d.net import Network

    host = options.get("mqtt_host", "a40nr6osvmmaw-ats.iot.eu-west-3.amazonaws.com")
    port = options.get("mqtt_port", 8883)
    interval = options.get("ble_advertising_units", 150)
    keepalive = options.get("mqtt_keepalive_s", 60)
    root = options.get("mqtt_topic_root", "marstek_energy")
    domain = options.get("http_domain", "hamedata.com")
    expected = {
        f'AT+QMTOPEN=0,"{host}",{port}',
        f'AT+QBLEADVPARAM={interval},{interval}',
        f'AT+QMTCFG="keepalive",0,{keepalive}',
        'AT+QMTCFG="ssl",0,1,0',
    }
    date_prefix = f'AT+QHTTPCFG="url","http://eu.{domain}/app/neng/getDateInfoeu.php?'
    if options.get('private_clock'):
        date_prefix += 'clock=1"'
    if 'http_timeout_s' in options:
        expected.update(f'AT+QHTTP{verb}={options["http_timeout_s"]}' for verb in ('GET', 'READ'))
    net = Network(mqtt="offline", http="offline", sockets="offline")
    local = options.get("local_json")
    if local:
        # Only the LAN time responder is present. No simulated vendor services.
        from datetime import datetime
        from .clock import body
        net.fake_cloud = False
        url = f"http://eu.{domain}/app/neng/getDateInfoeu.php?clock=1"
        net.add_http_rule("^" + re.escape(url) + "$", 200, body(datetime(2026, 1, 1)))
    strict = strict or 'reclaim_flash' in options
    setup = {"network": net, "uid": uid}
    if strict_seed is not None:
        if not strict:
            raise ValueError('strict_seed requires strict mode')
        setup['strict_seed'] = strict_seed
    if strict:
        setup['strict'] = True
    device = B2500(image, pv=[300, 300], control_kwargs=setup)
    discovery = options.get('mqtt_discovery')
    records = []
    period = options.get('mqtt_publish_interval_s', 10)
    if discovery:
        original = net.mqtt_publish

        def observe(session, topic, payload, qos, retain):
            if topic.startswith(('homeassistant/', 'mf/')):
                records.append((round(device.time, 3), topic, bytes(payload).decode('utf-8'), bool(retain)))
            return original(session, topic, payload, qos, retain)

        net.mqtt_publish = observe
    seen = set()
    reports = {}
    pending = []
    subscribed = []
    errors = []

    def at(line):
        if local and line.startswith('AT+QHTTPCFG="url","http') and not line.startswith(date_prefix):
            errors.append("unexpected HTTP destination during local trial")
        if line in expected:
            seen.add(line)
        elif line.startswith("AT+QMTOPEN="):
            errors.append("unexpected MQTT endpoint")
        elif line.startswith(date_prefix):
            seen.add(date_prefix)

    def request(topic, cmd, group):
        pending.append(group)
        device.control.mqtt_inject(topic, cmd)

    def subscribe(topic):
        if subscribed:
            return
        if not re.fullmatch(re.escape(root) + r"/HMA-1/App/[a-f0-9]{32}/ctrl", topic):
            errors.append("unexpected subscription")
            return
        subscribed.append(topic)
        if discovery:
            return
        # Allow firmware startup to finish before sending read requests.
        for delay, cmd, group in [(6, "cd=1", "runtime"), (9, "cd=13", "cells"), (12, "cd=16", "electrical")]:
            device.sim.after(delay, lambda c=cmd, g=group: request(topic, c, g))

    def publish(topic, payload):
        if not pending or topic != subscribed[0].replace("/App/", "/device/"):
            return
        try:
            line = bytes(payload).decode("ascii")
            if local and not line.startswith("["):
                return
            group, values = decode(line)
        except ValueError:
            return
        if group == pending[0]:
            pending.pop(0)
            reports[group] = line, values

    try:
        connect_house(device, House({"A": 400}))
        device.control.on("at", at)
        device.control.on("mqtt_subscribe", subscribe)
        device.control.on("mqtt_publish", publish)
        duration = 30 + 3 * period if discovery else 38
        if strict:
            duration = seconds or (observation_seconds(options) if discovery else 75)
        device.run(duration)
        if (strict or discovery) and (device.control.machine.fault or device.control.machine.reset_count != 1):
            errors.append("fault or reset in discovery trial")
        violations = device.control.machine.violations() if strict else []
        if any(not item['note'] for item in violations):
            errors.append("strict chip violation")
        status = device.status()
    finally:
        device.close()
    extra = dict(strict=True, seconds=duration, violations=violations) if strict else {}
    if discovery and subscribed:
        from .discovery import audit
        reports, extra['discovery'] = audit(
            records, subscribed[0].split('/')[3], period,
            controls=options.get('mqtt_controls', False), extended='balance_alert_mv' in options,
            detail=options.get('balance_detail', False), live=options.get('live_grid', False))
    missing = (expected | {date_prefix}) - seen
    if missing:
        errors.append(f"missing AT commands {sorted(missing)}")
    if len(reports) != 3:
        errors.append(f"expected runtime, cells and electrical replies, got {list(reports)}")
    if errors:
        raise ValueError(f"{digest(image)}: " + ", ".join(errors))
    runtime = reports["runtime"][1]
    cells = reports["cells"][1]
    voltage = reports["electrical"][1]["bv"]
    if (abs(runtime["pe"] - status["soc"]) > 2 or runtime["pv"] <= 0 or
            abs(voltage - status["pack_v"]) > 1 or
            not all(3000 < cells.get(f"a{i:x}", 0) < 3600 for i in range(14))):
        raise ValueError("telemetry inconsistent with the simulated plant")
    if options.get('balance_status') and (cells.get('bal') != 0 or 'bstat' not in cells):
        raise ValueError('missing or unexpected default AFE balance status')
    if options.get('heatsink_adc'):
        raw = reports['electrical'][1]
        from marsemu.plant.b2500 import heatsink_adc
        if any(raw.get(key) != heatsink_adc(25) for key in ('ntc1', 'ntc2')):
            raise ValueError("unexpected heatsink ADC counts")
    if local:
        if runtime.get("firmware") != firmware or runtime.get("fktc") not in ("ON", "OFF"):
            raise ValueError("runtime layout mismatch")
    return dict(sha256=digest(image), at=sorted(seen), topic_root=root, soc=runtime["pe"],
                pv_w=runtime["pv"], pack_v=voltage, replies=list(reports), **extra), [
                    line for line, _ in reports.values()]


def strict_delta(before, after):
    """Surface extra chip notes even when the emulator classified them as nonfatal."""
    def key(item):
        return item['kind'], item['pc'], item['text']

    counts = {key(v): v['count'] for v in before['violations']}
    return [dict(v, stock_count=counts.get(key(v), 0)) for v in after['violations']
            if v['count'] > counts.get(key(v), 0)]


def compare(stock, candidate, options):
    if build(stock, options)[0] != candidate:
        raise ValueError("candidate differs from recipe build")
    from . import catalog, portable
    from .profile.targets import TARGETS
    if digest(stock) not in TARGETS:
        return portable.compare(stock, candidate, catalog.identify(stock), options)
    with ProcessPoolExecutor(max_workers=2) as pool:
        target = TARGETS[digest(stock)]
        firmware = target.binding.telemetry.firmware if target.native_mqtt else None
        strict = 'reclaim_flash' in options or (options.get('local_json', False) and
                                                 target.binding.compact)
        seconds = None
        if strict and options.get('mqtt_discovery'):
            seconds = observation_seconds(options)
        (before, _), (after, replies) = pool.map(boot, (stock, candidate), ({}, options),
                                                 (strict, strict), (seconds, seconds), (firmware, firmware))
    if abs(before["soc"] - after["soc"]) > 1 or abs(before["pv_w"] - after["pv_w"]) > 25:
        raise ValueError("unexpected charge or PV deviation from stock")
    result = {"stock": before, "candidate": after}
    if strict:
        result['additional_notes'] = strict_delta(before, after)
    return result, replies


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--telemetry", type=Path, help="save the three candidate replies to a new file")
    args = parser.parse_args()
    try:
        options = read_json(args.recipe)
        stock = args.stock.read_bytes()
        candidate = args.candidate.read_bytes()
        report, replies = compare(stock, candidate, options)
        if args.telemetry and replies:
            with args.telemetry.open("x", encoding="ascii") as output:
                output.write("\n".join(replies) + "\n")
        print(json.dumps(report, indent=2))
    except (OSError, ValueError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
