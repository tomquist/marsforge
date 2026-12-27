"""Cross-check Marsemu evidence against the catalog and optional local archive."""
import json
import os
from pathlib import Path
import unittest

from devices.b2500 import build, catalog, matrix, ota, staged

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "verification/b2500"


def rows(name):
    for line in (DATA / name).read_text().splitlines():
        yield json.loads(line)


class Records(unittest.TestCase):
    def source(self, sha):
        info = catalog.CATALOG[sha]
        if os.getenv("B2500_ARCHIVE"):
            data = (Path(os.environ["B2500_ARCHIVE"]) / info["files"][0]).read_bytes()
            self.assertEqual(build.digest(data), sha)
            return data

    def test_inventory(self):
        items = list(rows("matrix.jsonl"))
        self.assertCountEqual([row["stock"] for row in items], catalog.CATALOG.keys())
        for row in items:
            sha = row["stock"]
            original = self.source(sha)
            if catalog.CATALOG[sha]["layout"] == "migration":
                self.assertNotIn("patched", row)
            elif original:
                image, _ = build.build(original, matrix.RECIPE)
                self.assertEqual(row["patched"], build.digest(image))

    def test_staged(self):
        items = list(rows("staged.jsonl"))
        self.assertCountEqual([row["stock"] for row in items],
                              [k for k, v in catalog.CATALOG.items() if v["app"] == staged.APP])
        for row in items:
            first, last = row["install"], row["restore"]
            self.assertEqual(first["flash"], last["source"])
            self.assertEqual(first["source"], row["stock"])
            self.assertTrue(first["reset"] and last["reset"])
            original = self.source(row["stock"])
            if original:
                image, _ = build.build(original, matrix.RECIPE)
                self.assertEqual(first["application"], build.digest(image[staged.APP:]))
                self.assertEqual(last["application"], build.digest(original[staged.APP:]))

    def test_ble(self):
        loaders = set()
        for version, recipe in [("v230", "lab"), ("v232", "extended"),
                                ("v222", "portable"), ("hmj-v118", "portable")]:
            first, last = json.loads((DATA / f"ota-{version}.json").read_text())
            self.assertEqual(first["flash_sha256"], last["input_sha256"])
            self.assertEqual(first["input_sha256"], last["target_file"])
            original = self.source(last["target_file"])
            for report in first, last:
                self.assertEqual(report["bytes"], report["pages_read_back"] * ota.PAGE)
                self.assertEqual(report["bytes"], report["blocks_acknowledged"] * ota.BLOCK)
                for key in ("reset", "pending_cleared", "bootloader_and_header_preserved"):
                    self.assertTrue(report[key])
            suffix = "" if version == "v232" else "-" + version
            cut, recovered = json.loads((DATA / f"ota-interruption{suffix}.json").read_text())
            self.assertEqual(cut["flash_sha256"], recovered["input_sha256"])
            self.assertEqual(cut["pending"], 2)
            self.assertEqual(cut["blocks"] * ota.BLOCK, cut["page_count"] * ota.PAGE)
            self.assertLess(cut["blocks"], first["blocks_acknowledged"])
            for key in ("installed_app", "pages_read_back", "target_file", "pending_cleared",
                        "reset", "blocks_acknowledged", "bootloader_and_header_preserved"):
                self.assertEqual(last[key], recovered[key])
            if original:
                loaders.add(build.digest(original[:ota.HEADER]))
                image, _ = build.build(original, build.read_json(ROOT / "recipes/b2500" / (recipe+".json")))
                self.assertEqual(build.digest(image), first["target_file"])
                for report, target in [(first, image), (last, original)]:
                    self.assertEqual(report["installed_app"], build.digest(target[ota.APP:]))
        if loaders:
            self.assertEqual(loaders, set(ota.LOADERS))

    def test_combined(self):
        from devices.b2500.monitor import decode, publications
        from devices.b2500.programmer import prepare
        import tempfile
        report = json.loads((DATA / "combined.json").read_text())
        groups = dict(decode(line) for line in (DATA / "combined.txt").read_text().splitlines())
        announced = set()
        for name, values in groups.items():
            list(publications("demo", name, values, announced))
        self.assertEqual(len(announced), 85)
        self.assertTrue({"bal", "bstat", "balance_bits"} <= announced)
        self.assertEqual(groups["cells"]["bal"], 0)
        self.assertEqual(groups["cells"]["bstat"], 131)
        self.assertEqual(groups["runtime"]["pv"], report["candidate"]["pv_w"])
        stock = self.source(report["stock"]["sha256"])
        if stock:
            settings = build.read_json(ROOT / "recipes/b2500/observatory.json")
            image, manifest = build.build(stock, settings)
            self.assertEqual(build.digest(image), report["candidate"]["sha256"])
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp)/"bundle"
                build.save(path, stock, image, manifest)
                with self.assertRaisesRegex(ValueError, "balance_status"):
                    prepare(path, stock + bytes(65536))
