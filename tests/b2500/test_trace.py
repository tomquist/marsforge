import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest

from devices.b2500 import trace, faultfarm

BASE = Path(__file__).parents[2]
LINE = "pe=47,w1=200,w2=100,g1=50,g2=31"


class TraceTests(unittest.TestCase):
    def test_record_sanitizes_and_preserves_wire_units(self):
        rows = trace.capture(io.StringIO(LINE + ",mac=abc,password=test,id=123\n"
                                         "bv=46326,bc=-3200,ssid=wifi,serial=42\n"), 3000)
        self.assertEqual(rows[1], {"group": "electrical", "ms": 3000,
                                   "values": {"bv": 46326, "bc": -3200}})
        self.assertEqual(set(rows[0]["values"]), {"pe", "w1", "w2", "g1", "g2"})
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "record.jsonl"
            trace.save(path, rows)
            self.assertEqual(trace.read(path), rows)
            self.assertEqual(path.stat().st_mode & 0o077, 0)
            with self.assertRaises(FileExistsError):
                trace.save(path, [])
            self.assertEqual(trace.read(path), rows)

    def test_ambiguous_malformed_or_empty(self):
        for line in ("", "cd=31", LINE + ",pe=50", LINE + ",bv=10,bc=2", LINE + ",fktc=token",
                     "pe=-1,w1=0,w2=0,g1=1,g2=1", LINE + ",ss=" + "a" * 8192):
            with self.assertRaises(ValueError) as error:
                trace.capture(io.StringIO(line))
            self.assertNotIn("token", str(error.exception))

    def test_compare_fails_on_missing_added_shifted_and_reordered_reports(self):
        x = trace.capture(io.StringIO(LINE + "\nbv=46500,bc=10"), 3000)
        self.assertEqual(trace.compare(x, x, 0)["status"], "pass")
        for y in [x[:1], x[::-1], [x[0], dict(x[1], ms=3501)],
                  [x[0], dict(x[1], values={"bv": 46000, "bc": 10})],
                  [x[0], dict(x[1], values={"bv": 46500, "bc": 10, "ntc2": 1})]]:
            self.assertEqual(trace.compare(x, y, 500)["status"], "fail")
        self.assertEqual(trace.compare(x, [x[0], dict(x[1], ms=3500)], 500)["status"], "pass")

    def test_reject_unsafe_file_content(self):
        inputs = '{"ms":0,"pv1_w":100,"pv2_w":100,"house_w":100}'
        row = '{"group":"electrical","ms":0,"values":{"bv":1,"bc":0}}'
        bad = ((row.replace("0}}", "true}}"), False), (row.replace("0}}", '0,"id":2}}'), False),
               (row.replace('"ms":0', '"ms":0,"ms":0'), False),
               (row.replace('"ms":0', '"ms":-1'), False), (inputs + "\n" + inputs, True),
               (inputs.replace("100", "50000"), True), (inputs.replace("100", "NaN"), True))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "fixture"
            for value, is_inputs in bad:
                path.write_text(value)
                with self.assertRaises(ValueError):
                    trace.read(path, inputs=is_inputs)

    def test_fault_grid_size(self):
        self.assertEqual(len(list(faultfarm.vectors())), 3120)

    @unittest.skipUnless(importlib.util.find_spec("marsemu"), "requires Marsemu")
    def test_sensor_fault_boundaries(self):
        from marsemu.periph.sh367309 import Sh367309
        if not hasattr(Sh367309, 'balancing'):
            self.skipTest("requires Marsemu c6917e9 model")
        plant = faultfarm.bench()
        for cycles, expected in ((399, []), (400, ["OV"])):
            self.assertEqual(faultfarm.exercise(plant, ("cell", 50, 0, {"cell1": 4101}, cycles)),
                             (expected, None))
            self.assertFalse(plant.overrides)
        self.assertEqual(faultfarm.exercise(plant, ("combined", 95, -5,
                         {"cell7": 4101, "ntc3": "short"}, 400)), (["OTC", "OTD", "OV"], None))

    def test_report_caps_counterexamples_but_counts_all(self):
        rows = trace.capture(io.StringIO((LINE + "\n") * 55), 1000)
        changed = trace.capture(io.StringIO((LINE.replace("pe=47", "pe=20") + "\n") * 55), 1000)
        result = trace.compare(rows, changed, 500)
        self.assertEqual(len(result["first_mismatches"]), 20)
        self.assertEqual(result["mismatches"], 55)
        self.assertEqual(result["max_abs_delta"]["runtime.pe"], 27)

    def test_sensor_campaign_record(self):
        record = json.loads((BASE / "verification/b2500/v4/faultfarm.json").read_text())
        self.assertEqual(record["status"], "pass")
        self.assertEqual(record["cases"], 3120)
        self.assertEqual(record["failed"], 0)
        self.assertEqual(record["planned_cycles"], sum(v[-1]+20 for v in faultfarm.vectors()))
        self.assertEqual(record["trips"], {"UTC": 255, "UTD": 255, "OTC": 255, "OTD": 255, "OV": 630, "UV": 210})

    def test_trace_record(self):
        data = BASE / "verification/b2500/v4"
        prior = json.loads((data / "trace.json").read_text())
        reference = trace.read(data / "trace-reference.jsonl")
        observed = trace.read(data / "trace-observed.jsonl")
        self.assertEqual(reference, trace.capture((BASE / "verification/b2500/combined.txt").read_text().splitlines(), 3000))
        result = trace.compare(reference, observed, prior["jitter_ms"])
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["compared"], 81)
        self.assertEqual(result, {key: prior[key] for key in result})
        self.assertEqual(prior["conditions"], trace.read(data / "trace-inputs.jsonl", inputs=True))

    def test_dynamic_campaign_record(self):
        record = json.loads((BASE / "verification/b2500/v4/faultfarm-plant.json").read_text())
        self.assertEqual(record["status"], "pass")
        self.assertEqual(record["cases"], 40)
        self.assertEqual(record["failed"], 0)
        self.assertEqual(record["ticks_per_case"], 2000)
        cases = set()
        for row in record["results"]:
            cases.add((row["profile"], row["extensions"], row["soc"], row["ntc2"]))
            self.assertFalse(row["errors"])
            self.assertGreater(row["peak_ac_w"], 0)
            expected = {"UTC", "UTD"} if row["ntc2"] == "open" else {"OTC", "OTD"}
            self.assertTrue(expected <= set(row["trips"]))
        self.assertEqual(len(cases), 40)
