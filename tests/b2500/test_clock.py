from datetime import datetime, timezone
import http.client
import threading
import unittest

from devices.b2500.clock import server, body


class ClockTests(unittest.TestCase):
    def test_format(self):
        self.assertEqual(body(datetime(2026, 5, 6, 7, 8, 9)), b'_2026_05_06_07_08_09_04_0_0_0')

    def test_clock_only(self):
        try:
            httpd = server('eu', timezone.utc, 0)
        except PermissionError:
            self.skipTest('loopback disabled')
        with httpd:
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                client = http.client.HTTPConnection(*httpd.server_address, timeout=5)
                for query, code in [('uid=example', 404), ('clock=1', 200)]:
                    client.request('GET', '/app/neng/getDateInfoeu.php?' + query)
                    response = client.getresponse()
                    self.assertEqual(response.status, code)
                    data = response.read()
                    if code == 200:
                        self.assertTrue(data.endswith(b'_04_0_0_0'))
                client.close()
            finally:
                httpd.shutdown()
                thread.join()
