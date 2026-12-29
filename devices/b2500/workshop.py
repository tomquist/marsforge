"""Choose features for one original B2500 file and review a private build locally."""
import argparse
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import parse_qsl
from zipfile import ZipFile, ZIP_DEFLATED

from .build import build, read_json, unique
from .catalog import identify
from .guide import catalogue, resolve, FIELDS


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
    folder = Path(__file__).parents[2] / 'recipes/b2500'
    if name not in {p.stem for p in folder.glob('*.json')}:
        raise ValueError('unknown preset')
    return read_json(folder / f'{name}.json')


def bundle(stock, form):
    # Retain the old /build endpoint for saved forms and scripted clients.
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
    return archive(stock, options)


def archive(stock, options):
    patched, manifest = build(stock, options)
    out = BytesIO()
    with ZipFile(out, 'w', compression=ZIP_DEFLATED) as z:
        z.writestr('stock.bin', stock)
        z.writestr('patched.bin', patched)
        for name, obj in [('manifest', manifest), ('recipe', options)]:
            z.writestr(name + '.json', json.dumps(obj, sort_keys=True, indent=2) + '\n')
    return out.getvalue()


def selection(stock, form):
    fields = unique(parse_qsl(form, strict_parsing=True, keep_blank_values=True, max_num_fields=64))
    selected = [k[4:] for k in fields if k.startswith('use_')]
    for key in selected:
        if fields.pop('use_' + key) != 'on':
            raise ValueError('Invalid feature selection.')
    name, groups = catalogue(stock)
    resolved, options = resolve(groups, selected, fields)
    return name, selected, resolved, options


def frame(name, content):
    return f"""<!doctype html><html lang=en><meta charset=utf-8>
<meta name=viewport content="width=device-width, initial-scale=1">
<title>Marsforge · B2500</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:#f4f6f2;color:#163532;font:16px/1.5 system-ui}}
main{{margin:auto;max-width:780px;padding:36px 5% 90px}}small,strong,summary{{color:#10665a}}
h1{{line-height:1.12;letter-spacing:-.04em;font-size:clamp(2rem,6vw,3rem);margin:.5em 0}}
h2{{margin:32px 0 12px;font-size:1.2rem}}article{{margin:9px 0;background:white;border:1px solid #d5dfd9;padding:16px 20px;border-radius:12px}}
article:has(:checked){{border-color:#168372;background:#f1fffa}}p{{margin:6px 0 12px}}
input[type=checkbox]{{width:19px;height:19px;vertical-align:middle;accent-color:#096557;margin:0 10px 0 0}}
label,summary,button{{cursor:pointer}}label{{display:block;font-weight:600}}article p{{color:#435754}}
select,input:not([type=checkbox]){{display:block;max-width:100%;margin:4px 0 10px;padding:8px;font:inherit;border:1px solid #869c96;border-radius:6px}}
footer{{position:sticky;bottom:0;background:#f4f6f2;padding:14px 0;border-top:1px solid #c6d6d1}}
button{{padding:12px 20px;border:0;border-radius:8px;background:#075e53;color:white;font:bold 16px system-ui}}
aside{{background:#fff1d2;padding:14px 18px;border-radius:10px;margin:12px 0}}code,pre{{overflow-wrap:anywhere;white-space:pre-wrap}}
</style><main><small>MARSFORGE &nbsp; / &nbsp; B2500 &nbsp; / &nbsp; {escape(name)}</small>
{content}</main></html>""".encode()


def page(stock, form='', error=''):
    name, groups = catalogue(stock)
    fields = dict(parse_qsl(form, keep_blank_values=True))
    all_features = {k: f for group in groups.values() for k, f in group.items()}
    parts = ['''<h1>What would you like to change?</h1>
<p>Choose one or more features. We'll check them together and show everything they require before you download a copy. Nothing is sent to a battery.</p>''']
    if error:
        parts.append(f'<aside role=alert>{escape(error)}</aside>')
    # Derive the live dependency highlights from the same resolver used for
    # downloads. The review works even in browsers without CSS :has support.
    parents = {key: [] for key in all_features}
    for key in all_features:
        resolved, _ = resolve(groups, [key], {})
        for dep in resolved.keys() - {key}:
            parents[dep].append(f'[name=use_{key}]:checked')
    parts.append('<style>.automatic,.notice{display:none}')
    for key, selectors in parents.items():
        if selectors:
            active = f'form:has({",".join(selectors)})'
            parts.append(f'{active} #{key}:not(:has(:checked)) .automatic {{display:block;color:#80520d}}')
            if key == 'controls':
                parts.append(f'{active} .notice {{display:block}}')
    parts.append('</style><form action=/review method=post>')
    if 'controls' in all_features:
        parts.append('<aside class=notice>These choices also enable the five Home Assistant controls.</aside>')
    for title, group in groups.items():
        parts.append(f'<h2>{title}</h2>')
        for key, feature in group.items():
            checked = ' checked' if 'use_'+key in fields else ''
            parts.append(f'<article id={key}><label><input type=checkbox name=use_{key}{checked}>{feature.title}</label>'
                         f'<strong class=automatic>Included automatically</strong><p>{feature.effect}</p>')
            if feature.needs:
                deps = ' · '.join(all_features[k].title for k in feature.needs)
                parts.append(f'<small>Also adds &nbsp; {deps}</small>')
            settings = []
            for field, value in feature.options.items():
                if field in FIELDS:
                    kind = 'number' if type(value) is int else 'text'
                    current = escape(fields.get(field, str(value)))
                    if field == 'passthrough':
                        labels = {'off': 'Block direct solar', 'auto': 'Use normal routing',
                                  'direct': 'Request direct solar even before full charge'}
                        choices = ''.join(f'<option value="{k}"{" selected" if current == k else ""}>{text}</option>'
                                          for k, text in labels.items())
                        widget = f'<select name={field}>{choices}</select>'
                    else:
                        widget = f'<input name={field} type={kind} value="{current}">'
                    settings.append(f'<label>{FIELDS[field]}{widget}</label>')
            if settings:
                opened = ' open' if key == 'passthrough' or any(k in fields and fields[k] != str(v) for k,v in feature.options.items()) else ''
                parts.append(f'<details{opened}><summary>Settings</summary>{"".join(settings)}</details>')
            parts.append('</article>')
    parts.append('<footer><button>Review changes →</button></footer></form>')
    return frame(name, ''.join(parts))


def review(stock, form):
    name, chosen, resolved, options = selection(stock, form)
    build(stock, options)
    parts = ['<h1>Review your firmware</h1><p>These changes fit your file. This check does not test the battery in use.</p>']
    if options.get('passthrough') == 'direct' or 'power-controls' in resolved:
        parts.append('<aside>Direct solar can export power. Use the timer, allow surplus feed-in and select the direct path in the full-battery setting. Switching can interrupt output for 30 seconds. Only the switching sequence has been verified in simulation.</aside>')
    if 'local' in resolved:
        parts.append('<aside>You need a private MQTT server and a local time service. The vendor app may stop working. Restrict who can send commands even if you only add sensors.</aside>')
    if 'controls' in resolved:
        parts.append('<aside>This build allows settings to be changed through Home Assistant. The battery may export electricity.</aside>')
    for manual, title in [(True, 'Your choices'), (False, 'Required by your choices')]:
        rows = []
        for key, feature in resolved.items():
            if (key in chosen) != manual:
                continue
            reason = '' if manual else '<small>Needed by ' + ', '.join(f.title for f in resolved.values() if key in f.needs) + '</small>'
            rows.append(f'<article><strong>{feature.title}</strong><p>{feature.effect}</p>{reason}</article>')
        if rows:
            parts.extend([f'<h2>{title}</h2>', *rows])
    if options.keys() & FIELDS.keys():
        parts.append('<h2>Settings</h2>')
    for key, value in options.items():
        if key in FIELDS:
            parts.append(f'<p>{FIELDS[key]} &nbsp; <strong>{escape(str(value))}</strong></p>')
    parts.append('''<h2>Save a private copy</h2>
<p>The ZIP contains your original file, the modified copy, the settings and a record of the changes. Extract it into a new folder. To check the files, run
<code>python -m marsforge b2500 check FOLDER</code> with the folder path. Use only in simulation.</p>
<form action=/download method=post>''')
    for key, value in parse_qsl(form, keep_blank_values=True):
        parts.append(f'<input type=hidden name="{escape(key)}" value="{escape(value)}">')
    parts.append('<button>Download ZIP</button> <button formaction=/edit>Edit choices</button></form>')
    return frame(name, ''.join(parts))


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
            if self.path not in ('/build','/review','/edit','/download') or self.headers.get_content_type() != 'application/x-www-form-urlencoded':
                return self.send_error(400)
            form = ''
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 2048:
                    return self.send_error(413)
                form = self.rfile.read(length).decode('ascii')
                if self.path == '/review':
                    return self.reply(review(stock, form), 'text/html; charset=utf-8')
                if self.path == '/edit':
                    return self.reply(page(stock, form), 'text/html; charset=utf-8')
                body = (archive(stock, selection(stock, form)[3]) if self.path == '/download'
                        else bundle(stock, form))
            except ValueError as exc:
                if self.path != '/build':
                    return self.reply(page(stock, form, str(exc)), 'text/html; charset=utf-8', 400)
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
