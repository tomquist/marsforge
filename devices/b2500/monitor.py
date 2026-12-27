"""Read one HMA-1 device MQTT payload per line. No battery commands."""
import argparse
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from . import diagnostics as diag

# Maps the B2500 v2 runtime, electrical and cell messages used by marsmod.
FIELDS = {
    "pe": ("Charge", "%"),
    "pv": ("Solar input", "W"),
    "output": ("Output", "W"),
    "kn": ("Capacity", "Wh"),
    "tl": ("Coolest", "°C"),
    "th": ("Warmest", "°C"),
    "ws": ("Wi-Fi", "dBm"),
    "st": ("CT transmitted power", "W"),
    "m3": ("Microinverter", "W"),
    "fktc": ("Full battery pass-through", ""),
    "bv": ("Pack voltage", "V"),
    "bc": ("Pack current", "A"),
}
for n in (1, 2):
    FIELDS.update({
        f"p{n}": (f"Pass-through {n}", ""),
        f"w{n}": (f"Input {n}", "W"),
        f"g{n}": (f"Output {n}", "W"),
        f"m{n}": (f"Input {n} voltage", "V"),
        f"i{n}": (f"Output {n} voltage", "V"),
        f"c{n}": (f"Input {n} current", "A"),
        f"c{n+2}": (f"Output {n} current", "A"),
    })
CELLS = diag.CELL_KEYS[""]
FIELDS.update(diag.FIELDS)
CLASSES = {"%": "battery", "W": "power", "Wh": "energy_storage", "°C": "temperature",
           "V": "voltage", "mV": "voltage", "A": "current", "dBm": "signal_strength"}


def decode(line, spread_limit=None):
    """Recognize the packet before interpreting shared keys like a0."""
    data = {}
    for pair in line.strip().split(","):
        k, sep, v = pair.partition("=")
        if sep and (k in FIELDS or k in diag.RAW):
            if k in data or not re.fullmatch(r"-?[0-9]{1,9}", v):
                raise ValueError("invalid or duplicate measurement")
            data[k] = int(v)
    if {"pe", "w1", "w2", "g1", "g2"} <= data.keys():
        if not 0 <= data["pe"] <= 100:
            raise ValueError("invalid charge")
        values = {k: data[k] for k in ("pe", "kn", "w1", "w2", "g1", "g2", "tl", "th", "ws", "st", "m3")
                  if k in data}
        if not -120 <= values.get("ws", 0) <= -1:
            values.pop("ws", None)
        if data.get("fktc") in (0, 1):
            values["fktc"] = "ON" if data["fktc"] else "OFF"
        for k in ("p1", "p2"):
            if k in data:
                values[k] = "ON" if data[k] & 2 else "OFF"
        values.update(pv=data["w1"] + data["w2"], output=data["g1"] + data["g2"])
        values.update(diag.runtime(data))
        return "runtime", values
    if {"bv", "bc"} <= data.keys():
        values = {k: data[k] / 1000 for k in
                  "bv bc m1 m2 i1 i2 c1 c2 c3 c4".split() if k in data}
        for prefix, v, c in (("ext1_", "sv", "sc"), ("ext2_", "lv", "lc")):
            if data.get(v, 0) > 0 and c in data:
                values[prefix + "voltage"] = data[v] / 1000
                values[prefix + "current"] = data[c] / 1000
        values.update(diag.heatsinks(data))
        return "electrical", values
    if set(CELLS) <= data.keys():
        return "cells", diag.cells(data, spread_limit)
    if {"dchrg_t", "seq_s"} <= data.keys() and "pe" not in data:
        values = diag.diagnosis(data)
        if values:
            return "diagnosis", values
    raise ValueError("unrecognized or empty report")


def publications(device, group, values, announced):
    """Yield (topic, object, retain) for Home Assistant MQTT discovery."""
    if not re.fullmatch("[a-z0-9_]{1,48}", device):
        raise ValueError("invalid device ID")
    uid = f"b2500_{device}"
    topic = f"b2500/{device}/{group}"
    for key in sorted(values.keys() - announced):
        label, unit = FIELDS[key]
        kind = "binary_sensor" if unit == "" else "sensor"
        config = {
            "device": {"identifiers": [uid], "name": f"B2500 {device}", "model": "HMA-1"},
            "unique_id": f"{uid}_{key}", "name": label, "state_topic": topic,
            "value_template": "{{ value_json['" + key + "'] | default(none) }}",
            "expire_after": expiry(group),
        }
        if unit:
            config.update(unit_of_measurement=unit, state_class="measurement")
            if unit in CLASSES:
                config["device_class"] = CLASSES[unit]
        if key.startswith("day_"):
            config.update(device_class="energy", state_class="total_increasing")
        if key in diag.PROBLEMS:
            config.update(device_class="problem", entity_category="diagnostic")
        yield f"homeassistant/{kind}/{uid}/{key}/config", config, True
        announced.add(key)
    yield topic, values, False


def expiry(group):
    return 600 if group == "diagnosis" else 180


def cell_chart(values):
    charts = []
    for prefix, name, _ in diag.PACKS:
        if prefix + "spread" not in values:
            continue
        low = values[prefix + "low"]
        scale = max(1, values[prefix + "spread"])
        bars = []
        for i, key in enumerate(diag.CELL_KEYS[prefix], 1):
            if prefix + key in values:
                delta = values[prefix + key] - low
                bars.append(f'<li><b>+{delta}</b><span style="height:{4 + 66*delta//scale}px"></span>{i:02}</li>')
        charts.append(f"<h3>{name} · mV above minimum ({low} mV)</h3><ol>{''.join(bars)}</ol>")
    return "".join(charts)


def dashboard(reports):
    sections = []
    for group, (stamp, values) in reports.items():
        age = int(time.monotonic() - stamp)
        status = "Stale · " if age >= expiry(group) else ""
        active = [FIELDS[k][0] for k in values if k in diag.PROBLEMS and values[k] == "ON"]
        warning = f"<aside>{' · '.join(active)}</aside>" if active else ""
        chart = cell_chart(values) if group == "cells" else ""
        cards = "".join(
            f"<div><dt>{label}</dt><dd>{escape(str(values[k]))} <small>{unit or ''}</small></dd></div>"
            for k, (label, unit) in FIELDS.items() if k in values)
        sections.append(f"<h2>{group.title()} · {status}received {age}s ago</h2>{warning}{chart}<dl>{cards}</dl>")
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="5"><title>B2500 · Monitor</title>
<style>
body{background:#102225;color:#eff8f5;font:16px system-ui;margin:6vh auto;padding:0 5%;max-width:980px}
h1{font-size:clamp(2rem,6vw,4rem);letter-spacing:-.05em;margin:.2em 0}
p,small{color:#92ddc2}h2{font-size:1rem;margin-top:2rem;color:#c1d5d4}
dl{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px}
div{background:#1b3438;border-radius:12px;padding:1rem}
dt{color:#c1d5d4;font-size:.88rem}dd{font-size:1.75rem;margin:.5rem 0 0;font-variant-numeric:tabular-nums}
aside{padding:1rem;background:#632d1e;color:#ffe1ce;border-radius:12px}
h3{font-size:.95rem}ol{display:flex;align-items:end;gap:4px;padding:0;overflow:auto}
li{display:grid;gap:5px;flex:1;text-align:center;color:#aaa;font:12px monospace}
span{background:#92ddc2;border-radius:4px}b{color:#fff}small{font-size:.95rem}</style><body><p>HMA-1 / READ ONLY</p><h1>B2500 monitor</h1>
""" + ("".join(sections) or "<p>Waiting for a report…</p>") + "</body></html>"


def server(port, reports):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                self.send_error(403)
                return
            if self.path != "/":
                self.send_error(404)
                return
            page = dashboard(reports.copy()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)
    return HTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", help="capture (default stdin)")
    parser.add_argument("--web", type=int, metavar="PORT", help="loopback dashboard")
    parser.add_argument("--spread-limit", type=int, metavar="MV", help="alert at this cell spread")
    ha = parser.add_mutually_exclusive_group()
    ha.add_argument("--json", action="store_true", help="one decoded JSON object per line")
    ha.add_argument("--changes", action="store_true", help="show only changed measurements")
    ha.add_argument("--export", metavar="ID", help="write MQTT publications as JSON lines")
    ha.add_argument("--publish", metavar="ID", help="send to local broker via mosquitto_pub")
    args = parser.parse_args()
    if args.spread_limit is not None and args.spread_limit < 1:
        parser.error("spread limit must be positive")
    device = args.export or args.publish
    if device is not None and not re.fullmatch("[a-z0-9_]{1,48}", device):
        parser.error("ID must be 1–48 lowercase letters, digits or underscores")
    reports = {}
    announced = set()
    if args.web is not None:
        httpd = server(args.web, reports)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        print(f"http://127.0.0.1:{httpd.server_port}/", file=sys.stderr, flush=True)
    source = args.file.open("rb") if args.file else sys.stdin.buffer
    for i, raw in enumerate(source, 1):
        try:
            group, values = decode(raw.decode("ascii"), args.spread_limit)
        except ValueError:
            print(f"Skipped report {i}", file=sys.stderr)
            continue
        previous = reports.get(group, (None, {}))[1]
        reports[group] = time.monotonic(), values
        if args.json:
            print(json.dumps({"group": group, "values": values}), flush=True)
            continue
        if not device:
            lines = []
            for key, value in values.items():
                if args.changes and previous.get(key) == value:
                    continue
                label, unit = FIELDS[key]
                mark = "! " if key in diag.PROBLEMS and value == "ON" else ""
                lines.append(f"{mark}{label} {value}{unit or ''}")
            if args.changes:
                lines.extend(f"{FIELDS[k][0]} unavailable" for k in sorted(previous.keys() - values.keys()))
            if lines:
                print(f"[{group}] " + "  ".join(lines), flush=True)
            continue
        for topic, payload, retain in publications(device, group, values, announced):
            if args.export:
                print(json.dumps(dict(topic=topic, payload=payload, retain=retain)), flush=True)
            else:
                cmd = ["mosquitto_pub", "-h", "127.0.0.1", "-q", "1", "-t", topic, "-s"]
                try:
                    subprocess.run(cmd + (["-r"] if retain else []), input=json.dumps(payload),
                                   text=True, timeout=10, check=True)
                except (OSError, subprocess.SubprocessError) as exc:
                    parser.error(f"broker publish failed: {exc}")
    if not reports:
        parser.error("no recognized reports")
    if args.web is not None:
        threading.Event().wait()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
