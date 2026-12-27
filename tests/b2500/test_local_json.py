import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, local_json, monitor, passthrough, preflight, trace

ROOT = Path(__file__).parents[2]
DATA = ROOT / "verification/b2500/local-json"
LINES = (DATA / "capture.txt").read_text().splitlines()
RECIPE = build.read_json(ROOT / "recipes/b2500/local.json")


class LocalReports(unittest.TestCase):
    def test_wire_compatibility(self):
        old = (DATA.parent / "combined.txt").read_text().splitlines()
        # Compare simultaneous values. The corrected clock handoff changes
        # when the MCU samples power during the new capture.
        original_frames = (DATA / "wire-fixture.txt").read_text().splitlines()
        for original, new in zip(old, original_frames, strict=True):
            self.assertEqual(monitor.decode(original), monitor.decode(new))
            self.assertEqual(trace.parse(original), trace.parse(new))
            self.assertLess(len(new), len(original))
        self.assertEqual(passthrough.routing(old[0].encode()), passthrough.routing(original_frames[0].encode()))
        self.assertEqual(passthrough.routing(LINES[0].encode())["measured_output_w"], 86)

    def test_afe_missing(self):
        cells = json.loads(LINES[1])
        base = json.dumps(cells[:-2])
        self.assertNotIn("bal", local_json.unpack(base))
        self.assertEqual(monitor.decode(base)[1]["spread"], 0)

    def test_reject_bad_frames(self):
        for bad in ["[]", "[1,2]", "[13,null]", "{}", "[16,true]", "[99,0]",
                    LINES[1].replace("3308", "false", 1), LINES[1][:-1] + ",1]"]:
            with self.assertRaises(ValueError):
                local_json.unpack(bad)

    @unittest.skipUnless(os.getenv("B2500_STOCK"), "requires V232")
    def test_local_recipe(self):
        stock = Path(os.environ["B2500_STOCK"]).read_bytes()
        image, manifest = build.build(stock, RECIPE)
        self.assertEqual(len(stock), len(image))
        self.assertNotIn(b"hamedata.com", image)
        self.assertEqual(manifest["sha256"], build.read_json(DATA / "results.json")["candidate"]["sha256"])
        self.assertEqual(preflight.classify(RECIPE), "emulator_only")
        for key in RECIPE.keys() - {"local_json", "mqtt_port"}:
            with self.assertRaises(ValueError):
                build.build(stock, {k: v for k, v in RECIPE.items() if k != key})

    def test_package_templates(self):
        try:
            import yaml
            from jinja2 import Environment, StrictUndefined
        except ImportError:
            self.skipTest("requires PyYAML and Jinja2")
        config = yaml.safe_load((ROOT / "docs/b2500/local-mqtt.yaml").read_text())
        env = Environment(undefined=StrictUndefined)
        frames = list(map(json.loads, LINES))
        expected = [[50, 532, 86], [0, 0, 131], [46.326, 9.999, 3129, 3129]]
        for i, block in enumerate(config["template"]):
            condition = env.from_string(block["conditions"][0]["value_template"])
            for j, frame in enumerate(frames + [[], None, [1], "bad", {}]):
                match = condition.render(trigger={"payload_json": frame}).strip()
                self.assertEqual(match, str(i == j))
            actual = [float(env.from_string(item["state"]).render(trigger={"payload_json": frames[i]}))
                      for item in block["sensor"]]
            self.assertEqual(actual, expected[i])
