import re
import unittest

from devices.b2500.features import edits


class FeatureTests(unittest.TestCase):
    def test_numeric_ranges_and_defaults(self):
        for key, low, high, default, prefix in [
            ("mqtt_keepalive_s", 10, 99, 60, b'AT+QMTCFG="keepalive",0,'),
            ("ble_advertising_units", 100, 999, 150, b"AT+QBLEADVPARAM="),
        ]:
            self.assertEqual(edits({key: default}), [])
            for invalid in [True, None, str(low), float(high), low - 1, high + 1]:
                with self.subTest(key=key, invalid=invalid), self.assertRaises(ValueError):
                    edits({key: invalid})
            for value in (low, high):
                [(offset, old, new)] = edits({key: value})
                self.assertGreaterEqual(offset, 0x7800)
                self.assertEqual(len(old), len(new))
                params = [str(value)] * (2 if key.startswith("ble") else 1)
                self.assertEqual(new, prefix + ",".join(params).encode() + b"\r\n\0")

    def test_complete_topic_rewrite(self):
        for root in ("a", "garden_1-PV", "plant"):
            changes = edits({"mqtt_topic_root": root})
            self.assertEqual(len(changes), 10)
            self.assertEqual(sum(new.count(root.encode() + b"/") for _, _, new in changes), 11)
            end = 0x7800
            for offset, old, new in changes:
                self.assertGreaterEqual(offset, end)
                end = offset + len(old)
                self.assertEqual(len(old), len(new))
                self.assertTrue(new.endswith(b"\0"))
                expected = re.sub(b"(hame|marstek)_energy/", root.encode() + b"/", old)
                self.assertEqual(new.rstrip(b"\0"), expected.rstrip(b"\0"))

    def test_invalid_topic(self):
        for root in ("", "123456789012", "a/b", "#", "+", "%s", 'x"', "a\0", "é",
                     "a\n", [], 1, None):
            with self.subTest(root=root), self.assertRaises(ValueError):
                edits({"mqtt_topic_root": root})

    def test_unknown_option(self):
        with self.assertRaises(ValueError):
            edits({"typo": 42})
