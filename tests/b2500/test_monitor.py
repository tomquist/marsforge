import http.client
from pathlib import Path
import threading
import time
import unittest

from devices.b2500.monitor import CELLS, dashboard, decode, publications, server


RUNTIME = "pe=74,w1=201,w2=20,g1=180,g2=12,p1=1,p2=3,a0=70,ws=0,other=secret"


class MonitorTests(unittest.TestCase):
    def test_runtime(self):
        group, data = decode(RUNTIME)
        self.assertEqual(group, "runtime")
        self.assertEqual(data, dict(pe=74, w1=201, w2=20, g1=180, g2=12,
                                    p1="OFF", p2="ON", pv=221, output=192,
                                    input1="ON", input2="ON", soc=70))

    def test_bad_reports(self):
        for line in ("", "pe=57", RUNTIME + ",pe=12", RUNTIME.replace("74", "101"),
                     RUNTIME.replace("74", "nan"), "bv=<script>,bc=1"):
            with self.assertRaises(ValueError):
                decode(line)

    def test_cells(self):
        cells = ",".join(f"{k}={3200+i}" for i, k in enumerate(CELLS))
        self.assertEqual(decode(cells)[1]["spread"], 15)
        pack14 = cells.replace("3214", "0").replace("3215", "0")
        self.assertEqual(decode(pack14)[1]["spread"], 13)
        self.assertNotIn("spread", decode(cells.replace("3200", "0"))[1])

    def test_signed_current(self):
        self.assertEqual(decode("bb=1,bv=52801,bc=-1190"),
                         ("electrical", {"bv": 52.801, "bc": -1.19}))

    def test_discovery(self):
        announced = set()
        group, data = decode(RUNTIME)
        messages = list(publications("east", group, data, announced))
        self.assertEqual(messages[-1], ("b2500/east/runtime", data, False))
        for topic, config, retain in messages[:-1]:
            self.assertTrue(retain)
            self.assertTrue(topic.startswith("homeassistant/"))
            self.assertEqual(config["state_topic"], messages[-1][0])
            self.assertNotIn("command_topic", config)
        self.assertEqual(list(publications("east", group, data, announced)), messages[-1:])
        with self.assertRaises(ValueError):
            list(publications("east/#", group, data, set()))

    def test_cold_extensions(self):
        capture = Path(__file__).with_name("cold.txt").read_text().splitlines()
        data = dict(decode(line, 20) for line in capture)
        self.assertEqual(data["runtime"]["ext1_charging"], "ON")
        self.assertEqual(data["runtime"]["ext2_discharging"], "ON")
        self.assertEqual(data["runtime"]["tl"], -12)
        self.assertEqual(data["runtime"]["lmf"], "ON")
        self.assertEqual(data["cells"]["highest"], "#04")
        self.assertEqual(data["cells"]["spread"], 29)
        self.assertEqual(data["cells"]["wide"], "ON")
        self.assertEqual(data["cells"]["ext1_wide"], "OFF")
        self.assertEqual(data["cells"]["sum"], data["electrical"]["bv"])
        self.assertEqual(data["electrical"]["ext2_voltage"], 46.2)
        self.assertEqual(data["diagnosis"]["phase"], "Idle")
        html = dashboard({"cells": (time.monotonic(), data["cells"])})
        self.assertIn("+29", html)
        self.assertIn("Host spread limit reached", html)
        announced = set()
        for group, values in data.items():
            list(publications("east", group, values, announced))
        self.assertEqual(len(announced), sum(map(len, data.values())))

    def test_fault_flags(self):
        _, status = decode(RUNTIME + ",tc=1,tf=0,l0=12")
        self.assertEqual(status["tc"], "ON")
        self.assertEqual(status["tf"], "OFF")
        self.assertEqual(status["dod"], "ON")
        self.assertEqual(status["uv_alarm"], "ON")
        self.assertEqual(decode("seq_s=2,dchrg_t=0")[1]["phase_fault"], "ON")

    def test_optional_heatsinks(self):
        # Counts from marsemu.plant.b2500.heatsink_adc at 25 and 80 Celsius.
        _, status = decode("bv=46000,bc=30,ntc1=3129,ntc2=1193")
        self.assertEqual(status["ntc1"], 3129)
        self.assertEqual(status["ntc1_c"], 25)
        self.assertEqual(status["ntc2_c"], 80)
        list(publications("east", "electrical", status, set()))
        _, rails = decode("bv=46000,bc=30,ntc1=0,ntc2=4095")
        self.assertNotIn("ntc1_c", rails)
        self.assertNotIn("ntc2_c", rails)
        with self.assertRaises(ValueError):
            decode("bv=46000,bc=30,ntc1=4096")

    def test_local_dashboard(self):
        try:
            httpd = server(0, {"runtime": (time.monotonic() - 181, decode(RUNTIME)[1])})
        except PermissionError:
            self.skipTest("loopback sockets blocked by sandbox")
        with httpd:
            thread = threading.Thread(target=httpd.serve_forever)
            thread.start()
            try:
                client = http.client.HTTPConnection(*httpd.server_address, timeout=3)
                client.request("GET", "/")
                page = client.getresponse().read()
                self.assertIn(b"Stale", page)
                self.assertIn(b"221", page)
                self.assertNotIn(b"secret", page)
                client.request("GET", "/", headers={"Host": "example.com"})
                self.assertEqual(client.getresponse().status, 403)
                client.close()
            finally:
                httpd.shutdown()
                thread.join()
