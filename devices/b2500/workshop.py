"""Loopback-only recipe editor. Read one fixed stock image and return a ZIP."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import parse_qsl
from zipfile import ZipFile, ZIP_DEFLATED

from .build import build, digest, unique
from .profile import VERSIONS
from .catalog import identify


def bundle(stock, form):
    raw = unique(parse_qsl(form, strict_parsing=True, max_num_fields=12))
    options = {}
    if 'preset' in raw:
        allowed = {'mqtt_host', 'mqtt_port', 'mqtt_publish_interval_s', 'balance_alert_mv',
                   'grid_import_w', 'grid_deadband_w', 'grid_ramp_w'}
        preset = raw.pop('preset')
        if preset in ('v51', 'v52'):
            allowed.add('default_schedule_w')
            options['quiet_discovery'] = True
            if preset == 'v52':
                options['balance_detail'] = True
        if preset not in ('v5', 'v51', 'v52') or raw.keys() != allowed or any(not v for v in raw.values()):
            raise ValueError('invalid v5 settings')
        options.update(mqtt_topic_root='marsforge', http_domain='home.arpa', private_clock=True,
                       heatsink_adc=True, balance_status=True, local_json=True, mqtt_discovery=True,
                       mqtt_controls=True, reclaim_flash=True)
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


def preset_form(preset, label, count):
    schedule = '' if preset == 'v5' else """
<label>Factory schedule (W)
<input name=default_schedule_w type=number min=50 max=255 value=100 required>
Applies when defaults load. Existing schedules can still export power.</label>"""
    return f"""
<details><summary>{label} · Home Assistant and adaptive power</summary>
<p>Emulator only. This profile includes local MQTT, {count} sensors and five controls.
A local clock responder is required. The import target cannot prevent export.
Keep the archive private. It contains firmware and provisioning data.</p>
<form action=/build method=post>
<input name=preset type=hidden value={preset}>
<section>
{schedule}
<label>LAN broker<input name=mqtt_host value=mqtt.home.arpa required></label>
<label>MQTT port<input name=mqtt_port type=number min=1 max=65535 value=8883 required></label>
<label>Reporting interval (s)<input name=mqtt_publish_interval_s type=number min=10 max=30 value=10 required></label>
<label>Cell spread alert (mV)<input name=balance_alert_mv type=number min=1 max=500 value=50 required></label>
<label>Grid import target (W)<input name=grid_import_w type=number min=0 max=100 value=30 required></label>
<label>Import deadband (W)<input name=grid_deadband_w type=number min=0 max=15 value=0 required></label>
<label>Positive error cap (0 or 50–800 W)<input name=grid_ramp_w type=number min=0 max=800 value=0 required></label>
</section>
<p>Use zero for all three grid settings to keep stock regulation. The spread alert
does not change balancing or protection thresholds.</p>
<button>Download {label} simulation bundle ↓</button></form></details>"""


def page(stock):
    entry = identify(stock)
    version = VERSIONS.get(digest(stock))
    name = f'HMA-1 V{version}' if version else entry['name']
    extra = '' if version != 232 else """
<label>Clock timeout (10–59 s)<input name=http_timeout_s type=number min=10 max=59 placeholder=60></label>
<label><input name=private_clock type=checkbox> Remove clock query identifiers</label>
<label><input name=heatsink_adc type=checkbox> Include both heatsink ADC readings</label>
<label><input name=balance_status type=checkbox> Read balance mask (emulator only)</label>"""
    v5 = ''.join(preset_form(preset, label, count) for preset, label, count in (
        ('v52', 'V5.2', 51), ('v51', 'V5.1', 47), ('v5', 'V5', 47))) if version == 232 else ''
    if v5:
        v5 += '<h2>Individual patches</h2>'
    advanced = """<label>MQTT host<input name=mqtt_host maxlength=63 placeholder="Stock broker"></label>
<label>MQTT port<input name=mqtt_port type=number min=1 max=65535 placeholder=8883></label>
<label>Topic root<input name=mqtt_topic_root maxlength=11 placeholder="Stock topics"></label>
<label><input name=fix_duplicate_h2 type=checkbox> Rename duplicate h2 field to h3</label>""" if version else ""
    hint = ("A custom MQTT host defaults to port 8883." if version else
            "Portable profile. Use exactly 12 characters for a replacement HTTP domain. Emulator builds only.")
    return f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>B2500 workshop</title><style>
body{{margin:6vh auto;padding:0 6%;max-width:760px;background:#102225;color:#eff8f5;font:16px/1.5 system-ui}}
h1{{font-size:clamp(2rem,6vw,4rem);line-height:1;letter-spacing:-.05em;margin:12px 0}}
code{{overflow-wrap:anywhere}}small,code{{color:#92ddc2}}
section{{background:#1b3438;border-radius:16px;padding:24px;display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:20px}}
input:not([type=checkbox]){{display:block;box-sizing:border-box;width:100%;margin-top:5px;padding:10px;background:#102225;border:1px solid #638686;color:white;border-radius:6px;font:inherit}}
summary{{cursor:pointer;color:#92ddc2;font-weight:bold}}details{{margin-top:24px}}input{{accent-color:#92ddc2}}button{{padding:14px 22px;background:#92ddc2;border:none;color:#102225;border-radius:40px;font:bold 16px system-ui;cursor:pointer}}
</style><main><small>{name} &nbsp; / &nbsp; VERIFIED STOCK HASH</small>
<h1>B2500 workshop</h1><code>{digest(stock)}</code>
{v5}
<p>Choose one or more changes. Blank fields keep the original settings. {hint}</p>
<form action=/build method=post><section>
{advanced}
<label>Keepalive (10–99 s)<input name=mqtt_keepalive_s type=number min=10 max=99 placeholder=60></label>
<label>HTTP domain<input name=http_domain maxlength=12 placeholder=hamedata.com></label>
<label>BLE interval (100–999 units)<input name=ble_advertising_units type=number min=100 max=999 placeholder=150></label>
{extra}
</section><p>Only use trusted endpoints. HTTP stays unencrypted. Changing servers can interrupt cloud service. The archive includes private firmware. Test in Marsemu before hardware evaluation.</p>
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
