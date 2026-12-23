"""Unit tests for APX IDL v1.2 detection and upgrade helper."""
# pylint: disable=missing-class-docstring, missing-function-docstring
from io import StringIO
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

import apx  # noqa: E402
from apx.base import TypeCode  # noqa: E402
from apx.exception import VersionError  # noqa: E402
from apx.parser import (  # noqa: E402
    NodeParser,
    inspect_v12_text,
)
from apx.writer import upgrade_v12_file, upgrade_v12_text  # noqa: E402

V12_PURE_ASCII = """\
APX/1.2
N"LegacyNode"
P"Speed"S:=0
R"Label"a[10]:="Hello"
"""

V12_UTF8_DIRECT = """\
APX/1.2
N"CityNode"
P"City"a[16]:="Malmö"
R"Code"C:=0
"""

V12_UTF8_TYPEREF_AND_RECORD = """\
APX/1.2
N"RecordNode"
T"CityName_T"a[16]
P"HomeCity"T[0]:="Malmö"
P"Info"{"city"a[16]"id"C}:={"Göteborg",7}
"""

V12_UTF8_TOO_LONG = """\
APX/1.2
N"ShortNode"
P"City"a[5]:="Malmö"
"""

V12_LEGACY_U = """\
APX/1.2
N"Int64Node"
P"BigSigned"u:=0
R"BigUnsigned"U:=0
"""

V13_VALID = """\
APX/1.3
N"ModernNode"
P"City"A[16]:="Malmö"
R"Speed"S:=0
"""


class TestV12UpgradeHelper(unittest.TestCase):

    def test_v13_no_upgrade_needed(self):
        report = inspect_v12_text(V13_VALID)
        self.assertFalse(report.is_v12)
        self.assertEqual(report.source_version, (1, 3))
        self.assertTrue(report.can_auto_upgrade)
        self.assertEqual(report.issues, ())

        warn_buf = StringIO()
        node = NodeParser().loads(V13_VALID, warn_stream=warn_buf)
        self.assertEqual(node.name, "ModernNode")
        self.assertEqual(warn_buf.getvalue(), "")

    def test_v12_pure_ascii_warns_by_default_and_silent_with_auto_upgrade(self):
        report = inspect_v12_text(V12_PURE_ASCII)
        self.assertTrue(report.is_v12)
        self.assertTrue(report.can_auto_upgrade)
        self.assertEqual(report.issues, ())
        self.assertIn("APX/1.3", report.format_message())

        warn_buf = StringIO()
        with self.assertRaises(VersionError):
            NodeParser().loads(V12_PURE_ASCII, warn_stream=warn_buf)
        self.assertIn("APX/1.2", warn_buf.getvalue())
        self.assertIn("APX/1.3", warn_buf.getvalue())

        # Silent auto-upgrade succeeds without writing to warn_stream
        silent_buf = StringIO()
        node = NodeParser().loads(V12_PURE_ASCII, auto_upgrade=True, warn_stream=silent_buf)
        self.assertEqual(silent_buf.getvalue(), "")
        self.assertEqual(node.name, "LegacyNode")
        assert node.require_ports[0].effective_element is not None
        self.assertEqual(node.require_ports[0].effective_element.type_code, TypeCode.CHAR)

    def test_v12_utf8_initializer_detects_and_converts_a_to_A(self):
        report = inspect_v12_text(V12_UTF8_DIRECT)
        self.assertTrue(report.is_v12)
        self.assertTrue(report.can_auto_upgrade)
        self.assertEqual(len(report.issues), 1)
        self.assertEqual(report.issues[0].kind, "utf8_char_init")
        self.assertIn("Port 'City'", report.issues[0].location)
        self.assertIn("replace 'a' with 'A'", report.format_message())

        # Default loads warns & raises VersionError
        warn_buf = StringIO()
        with self.assertRaises(VersionError):
            NodeParser().loads(V12_UTF8_DIRECT, warn_stream=warn_buf)
        self.assertIn("replace 'a' with 'A'", warn_buf.getvalue())

        # Silent auto-upgrade converts 'a' -> 'A' and finalizes UTF-8 init value
        silent_buf = StringIO()
        node = NodeParser().loads(V12_UTF8_DIRECT, auto_upgrade=True, warn_stream=silent_buf)
        self.assertEqual(silent_buf.getvalue(), "")
        city_port = node.provide_ports[0]
        assert city_port.effective_element is not None
        self.assertEqual(city_port.effective_element.type_code, TypeCode.CHAR8)
        self.assertEqual(city_port.proper_init_value, "Malmö")

        # upgrade_v12_text emits APX/1.3 with A[16]
        upgraded_text, upgrade_report = upgrade_v12_text(V12_UTF8_DIRECT)
        self.assertTrue(upgrade_report.can_auto_upgrade)
        self.assertIn("APX/1.3\n", upgraded_text)
        self.assertIn('P"City"A[16]:="Malmö"', upgraded_text)

        # Client integration with auto_upgrade=True
        with apx.Client(V12_UTF8_DIRECT, auto_upgrade=True) as client:
            self.assertEqual(client.read("City"), "Malmö")

    def test_v12_utf8_via_typeref_and_record_field(self):
        upgraded_text, report = upgrade_v12_text(V12_UTF8_TYPEREF_AND_RECORD)
        self.assertTrue(report.can_auto_upgrade)
        self.assertEqual(len(report.issues), 2)
        self.assertIn('T"CityName_T"A[16]', upgraded_text)
        self.assertIn('"city"A[16]', upgraded_text)

        # Upgraded text parses cleanly as pure APX/1.3 without auto_upgrade
        node = NodeParser().loads(upgraded_text)
        self.assertEqual(node.name, "RecordNode")

    def test_v12_utf8_exceeding_array_len_blocks_auto_upgrade(self):
        # "Malmö" is 6 bytes in UTF-8, exceeds a[5]
        report = inspect_v12_text(V12_UTF8_TOO_LONG)
        self.assertFalse(report.can_auto_upgrade)
        self.assertEqual(report.issues[0].kind, "utf8_char_init_too_long")

        with self.assertRaises(VersionError):
            NodeParser().loads(V12_UTF8_TOO_LONG, auto_upgrade=True)

    def test_v12_legacy_u_typecodes_detected_and_blocked(self):
        report = inspect_v12_text(V12_LEGACY_U)
        self.assertTrue(report.is_v12)
        self.assertFalse(report.can_auto_upgrade)
        self.assertEqual(len(report.issues), 2)
        self.assertEqual([i.kind for i in report.issues], ["legacy_int64_typecode", "legacy_int64_typecode"])
        msg = report.format_message()
        self.assertIn("replace 'u' with 'q'", msg)
        self.assertIn("replace 'U' with 'Q'", msg)

        with self.assertRaises(VersionError):
            NodeParser().loads(V12_LEGACY_U, auto_upgrade=True)

    def test_upgrade_v12_file_on_disk(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src_path = Path(tmpdir) / "legacy.apx"
            dst_path = Path(tmpdir) / "upgraded.apx"
            src_path.write_text(V12_UTF8_DIRECT, encoding="utf-8")

            report = upgrade_v12_file(src_path, dst_path)
            self.assertTrue(report.is_v12)
            self.assertTrue(report.can_auto_upgrade)
            upgraded_content = dst_path.read_text(encoding="utf-8")
            self.assertTrue(upgraded_content.startswith("APX/1.3\n"))
            self.assertIn('P"City"A[16]:="Malmö"', upgraded_content)


if __name__ == "__main__":
    unittest.main()
