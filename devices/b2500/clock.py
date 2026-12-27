"""Private-clock companion. Place behind a local, access-controlled HTTP proxy."""
import argparse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def body(now):
    # The firmware requires all four trailing fields in this order.
    return now.strftime('_%Y_%m_%d_%H_%M_%S_04_0_0_0').encode('ascii')


def server(region, zone, port):
    if not re.fullmatch('[a-z]{1,6}', region):
        raise ValueError('invalid region')
    path = f'/app/neng/getDateInfo{region}.php?clock=1'

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # No logging of query strings, including legacy device IDs.

        def setup(self):
            super().setup()
            self.connection.settimeout(4)

        def do_GET(self):
            if self.path != path:
                return self.send_error(404)
            data = body(datetime.now(zone))
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

    return HTTPServer(('127.0.0.1', port), Handler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--region', default='eu')
    parser.add_argument('--zone', required=True, help='server IANA time zone')
    parser.add_argument('--port', type=int, default=8767)
    args = parser.parse_args()
    try:
        with server(args.region, ZoneInfo(args.zone), args.port) as httpd:
            print(f'Listening on 127.0.0.1:{httpd.server_port}', flush=True)
            httpd.serve_forever()
    except (ValueError, ZoneInfoNotFoundError, OSError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass
