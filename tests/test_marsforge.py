import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import marsforge
from core import bundles
from patches import apply_edits


class FrameworkTests(unittest.TestCase):
    def test_registration(self):
        for family in marsforge.FAMILIES:
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
                marsforge.main([family, "--help"])
            self.assertEqual(result.exception.code, 0)

    def test_unknown_family(self):
        with patch("marsforge.import_module") as loader, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                marsforge.main(["os", "inspect"])
            self.assertEqual(result.exception.code, 2)
            loader.assert_not_called()

    def test_family_independent_patch(self):
        stock = b"headabcd"
        self.assertEqual(apply_edits(stock, [(4, b"ab", b"cd")], 4), b"headcdcd")
        for change in [(0, b"he", b"xx"), (4, b"ab", b"x"), (4, b"xx", b"yy")]:
            with self.assertRaises(ValueError):
                apply_edits(stock, [change], 4)

    def test_family_supplies_rebuild(self):
        def rebuild(stock, options):
            return stock.upper(), {"options": options}

        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp) / "bundle"
            stock = b"abc"
            bundles.save(directory, stock, *rebuild(stock, {}))
            self.assertEqual(bundles.activate(directory, rebuild), bundles.digest(b"ABC"))
            self.assertEqual(bundles.activate(directory, rebuild, True), bundles.digest(stock))
            (directory / "patched.bin").write_bytes(b"bad")
            with self.assertRaises(ValueError):
                bundles.activate(directory, rebuild)
            self.assertEqual((directory / "active.bin").read_bytes(), stock)
