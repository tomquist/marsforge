"""Loopback-only recipe editor. Read one fixed stock image and return a ZIP."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import parse_qsl
from zipfile import ZipFile, ZIP_DEFLATED

from .build import build, digest, inspect, read_json, unique
from .discovery import entity_count
from .profile.targets import TARGETS
from .catalog import identify
from .guide import EXPLANATIONS, GROUPS


PRESETS = {
    'discovery': 'See readings in Home Assistant',
    'controls': 'Change battery settings in Home Assistant',
    'adaptive': 'Leave some demand on the grid',
    'quiet-start': 'Lower the factory output schedule',
    'cell-diagnostics': 'Watch cell voltages and temperature warnings',
    'live-control': 'Adjust the grid target while running',
    'local': 'Request data from my own software',
}


def preset_options(name):
    if name not in EXPLANATIONS:
        raise ValueError('unknown preset')
    return read_json(Path(__file__).parents[2] / 'recipes' / 'b2500' / f'{name}.json')


def bundle(stock, form):
    raw = unique(parse_qsl(form, strict_parsing=True, max_num_fields=12))
    options = {}
    if 'example' in raw:
        options = preset_options(raw.pop('example'))
        if raw:
            raise ValueError('examples use fixed settings')
    elif 'preset' in raw:
        if raw['preset'] not in PRESETS:
            raise ValueError('unknown editable preset')
        options = preset_options(raw.pop('preset'))
        allowed = options.keys() & {'mqtt_host', 'mqtt_port', 'mqtt_publish_interval_s', 'balance_alert_mv',
                                    'grid_import_w', 'grid_deadband_w', 'grid_ramp_w', 'default_schedule_w'}
        if raw.keys() != allowed or any(not v for v in raw.values()):
            raise ValueError('invalid native settings')
    for key, value in raw.items():
        if not value:
            continue
        if key in {'default_schedule_w', 'mqtt_publish_interval_s', 'balance_alert_mv', 'grid_import_w',
                   'grid_deadband_w', 'grid_ramp_w', 'mqtt_port', 'mqtt_keepalive_s', 'ble_advertising_units', 'http_timeout_s'}:
            value = int(value)
        elif key in {'private_clock', 'fix_duplicate_h2', 'heatsink_adc', 'balance_status'}:
            if value != 'on':
                raise ValueError('invalid toggle')
            value = True
        options[key] = value
    patched, manifest = build(stock, options)
    out = BytesIO()
    with ZipFile(out, 'w', compression=ZIP_DEFLATED) as z:
        z.writestr('stock.bin', stock)
        z.writestr('patched.bin', patched)
        for name, obj in [('manifest', manifest), ('recipe', options)]:
            z.writestr(name + '.json', json.dumps(obj, sort_keys=True, indent=2) + '\n')
    return out.getvalue()


def preset_form(preset, label):
    options = preset_options(preset)
    if not options.get('mqtt_controls'):
        period = ''
        mode = 'Responds to requests for runtime, cell and electrical reports.'
        if options.get('mqtt_discovery'):
            mode = f'Announces {entity_count(options)} sensors and publishes reports automatically.'
            period = """<label>Reporting interval (s)
<input name=mqtt_publish_interval_s type=number min=10 max=30 value=10 required></label>"""
        return f"""
<details><summary>{label}</summary>
<p>{EXPLANATIONS[preset]} <code>{preset}.json</code></p>
<p>Emulator only. {mode} A local clock responder is required.
Keep the archive private. It contains firmware and provisioning data.</p>
<form action=/build method=post>
<input name=preset type=hidden value={preset}>
<section>
<label>Local MQTT server<input name=mqtt_host value=mqtt.home.arpa required></label>
<label>MQTT port<input name=mqtt_port type=number min=1 max=65535 value=8883 required></label>
{period}
</section>
<button>Download {preset} ZIP ↓</button></form></details>"""
    policy = note = ''
    if 'balance_alert_mv' in options:
        policy = """<label>Cell spread alert (mV)<input name=balance_alert_mv type=number min=1 max=500 value=50 required></label>
<label>Grid import target (W)<input name=grid_import_w type=number min=0 max=100 value=30 required></label>
<label>Import deadband (W)<input name=grid_deadband_w type=number min=0 max=15 value=0 required></label>
<label>Positive error cap (0 or 50–800 W)<input name=grid_ramp_w type=number min=0 max=800 value=0 required></label>"""
        note = """<p>Set all three grid values to zero to keep the original power settings. The spread alert
does not change balancing or protection thresholds. A 30 W target asks the grid
to supply about 30 W of the load. The deadband ignores small amounts above target.
The cap limits each upward correction request, not the output power.</p>"""
    controls = 7 if options.get('live_grid') else 5
    count = entity_count(options) - controls
    schedule = '' if 'default_schedule_w' not in options else """
<label>Factory schedule (W)
<input name=default_schedule_w type=number min=50 max=255 value=100 required>
Applies when defaults load. Existing schedules can still export power.</label>"""
    return f"""
<details><summary>{label}</summary>
<p>{EXPLANATIONS[preset]} <code>{preset}.json</code></p>
<p>Emulator only. This profile includes local MQTT, {count} sensors and {controls} controls.
A local clock responder is required. The import target cannot prevent export.
Keep the archive private. It contains firmware and provisioning data.</p>
<form action=/build method=post>
<input name=preset type=hidden value={preset}>
<section>
{schedule}
<label>Local MQTT server<input name=mqtt_host value=mqtt.home.arpa required></label>
<label>MQTT port<input name=mqtt_port type=number min=1 max=65535 value=8883 required></label>
<label>Reporting interval (s)<input name=mqtt_publish_interval_s type=number min=10 max=30 value=10 required></label>
{policy}
</section>
{note}
<button>Download {preset} ZIP ↓</button></form></details>"""


def examples(names):
    sections = []
    for group, recipes in GROUPS.items():
        forms = []
        for key, text in recipes.items():
            if key + '.json' in names:
                forms.append(f"""<form action=/build method=post>
<p><strong>{key}.json</strong> · {text}</p>
<button name=example value="{key}">Download {key} ZIP ↓</button></form>""")
        if forms:
            sections.append(f"<details><summary>{group}</summary>{''.join(forms)}</details>")
    return ''.join(sections)


def page(stock):
    entry = inspect(stock)
    target = TARGETS.get(digest(stock))
    name = 'HMA-1 ' + target.binding.telemetry.firmware if target else entry['name']
    native = target and target.native_mqtt
    full = native and not target.binding.compact
    extra = '' if not full else """
<label>Clock timeout (10–59 s)<input name=http_timeout_s type=number min=10 max=59 placeholder=60></label>
<label><input name=private_clock type=checkbox> Omit the device ID and versions from clock requests only</label>
<label><input name=heatsink_adc type=checkbox> Show both raw heatsink readings (not °C)</label>
<label><input name=balance_status type=checkbox> Report which cells the controller asks to balance. This cannot start balancing.</label>"""
    presets = ''.join(preset_form(key, label) for key, label in PRESETS.items()
                      if key + '.json' in entry['recipes'])
    if presets:
        presets = '''<h2>Customize a local preset</h2>
<p>For readings alone, choose discovery. Each preset redirects traffic to a private
MQTT server and needs a local clock service. The vendor app may stop working.
Limit who can send commands. Even a sensor preset leaves the original command channel open.</p>
<p>The five controls change full-battery routing, surplus feed-in, charge priority,
adaptive mode and discharge depth. Balancing information is an estimate.
No preset guarantees zero export.</p>''' + presets
    advanced = """<label>MQTT host<input name=mqtt_host maxlength=63 placeholder="Stock broker"></label>
<label>MQTT port<input name=mqtt_port type=number min=1 max=65535 placeholder=8883></label>
<label>Shared prefix for MQTT messages<input name=mqtt_topic_root maxlength=11 placeholder="Stock topics"></label>
<label><input name=fix_duplicate_h2 type=checkbox> Rename the second h2 to h3 so parsers can keep both values</label>""" if target else ""
    hint = ("A custom MQTT host defaults to port 8883." if target else
            "Portable profile. Use exactly 12 characters for a replacement HTTP domain. Emulator builds only.")
    return f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>B2500 workshop</title><style>
body{{margin:6vh auto;padding:0 6%;max-width:760px;background:#102225;color:#eff8f5;font:16px/1.5 system-ui}}
h1{{font-size:clamp(2rem,6vw,4rem);line-height:1;letter-spacing:-.05em;margin:12px 0}}
code{{overflow-wrap:anywhere}}small,code{{color:#92ddc2}}
section{{background:#1b3438;border-radius:16px;padding:24px;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(230px,100%),1fr));gap:20px}}
input:not([type=checkbox]){{display:block;box-sizing:border-box;width:100%;margin-top:5px;padding:10px;background:#102225;border:1px solid #638686;color:white;border-radius:6px;font:inherit}}
summary{{cursor:pointer;color:#92ddc2;font-weight:bold}}details{{margin-top:12px;padding:12px 0;border-top:1px solid #335254}}button{{max-width:100%}}input{{accent-color:#92ddc2}}button{{padding:14px 22px;background:#92ddc2;border:none;color:#102225;border-radius:40px;font:bold 16px system-ui;cursor:pointer}}
</style><main><small>{name} &nbsp; / &nbsp; VERIFIED STOCK HASH</small>
<h1>B2500 workshop</h1>
<p><strong>Simulation only.</strong> This page builds a private ZIP on your computer.
It cannot install firmware on a battery.</p>
<details><summary>Check the original file</summary><code>{digest(stock)}</code></details>
<details><summary>What do I do with the download?</summary>
<p>Unzip into a new private folder. Keep stock.bin as your original.
From the project directory run <code>python -m marsforge b2500 check FOLDER</code>
with the extracted folder path. To try the modified file locally use
<code>install-emu</code> in place of <code>check</code>. Use <code>rollback-emu</code>
to switch back. These commands only change active.bin in that folder.</p></details>
<h2>Try a ready-made recipe</h2>
<p>Choose one ZIP. For a first trial, open Connection timing and choose portable.
These examples use fixed settings. Local reporting needs a private MQTT server and time service.
Changing servers can interrupt cloud access. Power settings can send electricity to the grid.</p>
{examples(entry['recipes'])}
{presets}
<h2>Or choose individual patches</h2>
<p>This form starts from stock. It ignores settings in other forms. Blank fields keep the original settings. {hint}</p>
<form action=/build method=post><section>
{advanced}
<label>MQTT idle check (10–99 s). Shorter means more traffic.<input name=mqtt_keepalive_s type=number min=10 max=99 placeholder=60></label>
<label>HTTP domain<input name=http_domain maxlength=12 placeholder=hamedata.com></label>
<label>Bluetooth advertising (100–999 units). Larger can slow discovery.<input name=ble_advertising_units type=number min=100 max=999 placeholder=150></label>
{extra}
</section><p>Only use trusted endpoints. HTTP stays unencrypted. Changing servers can interrupt cloud service. The archive includes private firmware. Use only in Marsemu.</p>
<button>Download build ↓</button></form></main></html>""".encode()


def server(stock, port):
    if identify(stock)['layout'] == 'migration':
        raise ValueError('migration utility has no normal application')
    html = page(stock)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def reply(self, body, mime, status=200):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy',
                             "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'")
            if mime == 'application/zip':
                self.send_header('Content-Disposition', 'attachment; filename="b2500-build.zip"')
            self.end_headers()
            self.wfile.write(body)

        def allowed(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def do_GET(self):
            if not self.allowed():
                return self.send_error(403)
            if self.path != '/':
                return self.send_error(404)
            self.reply(html, 'text/html; charset=utf-8')

        def do_POST(self):
            if not self.allowed() or self.headers.get('Origin') != 'http://' + self.headers['Host']:
                return self.send_error(403)
            if self.path != '/build' or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                return self.send_error(400)
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2048:
                    return self.send_error(413)
                body = bundle(stock, self.rfile.read(length).decode('ascii'))
            except ValueError as exc:
                return self.reply(str(exc).encode(), 'text/plain; charset=utf-8', 400)
            self.reply(body, 'application/zip')

    return HTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    try:
        with server(args.stock.read_bytes(), args.port) as httpd:
            print(f'http://127.0.0.1:{httpd.server_port}/', flush=True)
            httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
