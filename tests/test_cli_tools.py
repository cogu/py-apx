"""Unit tests for apx-transform and apx-size CLI tools."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from apx.cli.size import NodeSizes, calculate_node_sizes, format_node_sizes, main as size_main
from apx.cli.transform import main as transform_main
from apx.generator.packaging import compress_definition
from apx.parser import NodeParser


SAMPLE_NODE_A = """\
APX/1.3
N"NodeA"
T"Coord_t"{"x"l"y"l}
T"Pos_t"{"coord"T["Coord_t"]"heading"S}
T"Speed_t"S(0,250)
P"VehicleSpeed"T["Speed_t"]:=0
P"VehiclePos"T["Pos_t"]:={{0, 0}, 0}
R"Ignition"b:=0
"""

SAMPLE_NODE_B = """\
APX/1.3
N"NodeB"
T"Speed_t"S(0,250)
T"Temp_t"s(-40,125)
P"AmbientTemp"T["Temp_t"]:=20
R"MaxSpeed"T["Speed_t"]:=250
"""

SAMPLE_V12_NODE = """\
APX/1.2
N"LegacyNode"
T"Speed_t"S(0,250)
P"VehicleSpeed"T[0]:=0
"""

SAMPLE_BLOCKING_V12_NODE = """\
APX/1.2
N"Legacy64"
P"BigCounter"U:=0
"""


class _FakeStdin(StringIO):
    """Non-TTY StringIO helper simulating piped stdin."""

    def isatty(self) -> bool:
        return False


class TestApxSizeCli(unittest.TestCase):
    """Tests for apx-size CLI and size calculation helpers."""

    def test_size_on_file_and_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apx_path = Path(tmp) / "subdir" / "NodeA.apx"
            apx_path.parent.mkdir()
            apx_path.write_text(SAMPLE_NODE_A, encoding="utf-8")

            raw_bytes = SAMPLE_NODE_A.encode("utf-8")
            expected_sizes = NodeSizes(
                apx=len(raw_bytes),
                apx_compressed=len(compress_definition(raw_bytes)),
                in_data=1,
                out_data=12,
                cin=2,
                cout=4,
                require_ports=1,
                provide_ports=2,
            )
            expected_output = format_node_sizes("NodeA.apx", expected_sizes)

            stdout = StringIO()
            with redirect_stdout(stdout):
                rc = size_main([str(apx_path)])
            self.assertEqual(rc, 0)
            # First line must be basename without directories
            out_text = stdout.getvalue()
            self.assertEqual(out_text.strip(), expected_output)
            self.assertTrue(out_text.startswith("NodeA.apx\n"))
            self.assertIn("Uncompressed(.apx):", out_text)
            self.assertIn("Compressed(.apx):", out_text)
            self.assertIn("1 byte\n", out_text)
            self.assertIn("12 bytes\n", out_text)
            self.assertIn("2 bytes (1 port)\n", out_text)
            self.assertIn("4 bytes (2 ports)", out_text)

            stdout_pipe = StringIO()
            with patch.object(sys, "stdin", _FakeStdin(SAMPLE_NODE_A)), redirect_stdout(stdout_pipe):
                rc_pipe = size_main(["-"])
            self.assertEqual(rc_pipe, 0)
            self.assertEqual(stdout_pipe.getvalue().strip(), expected_output)

            stdout_json = StringIO()
            with redirect_stdout(stdout_json):
                rc_json = size_main(["--json", str(apx_path)])
            self.assertEqual(rc_json, 0)
            parsed = json.loads(stdout_json.getvalue())
            self.assertEqual(parsed["file"], "NodeA.apx")
            self.assertEqual(parsed["node"], "NodeA")
            self.assertEqual(parsed["type_references"], "name")
            self.assertEqual(parsed["in"], 1)
            self.assertEqual(parsed["out"], 12)
            self.assertEqual(parsed["cin"], 2)
            self.assertEqual(parsed["cout"], 4)
            self.assertEqual(parsed["require_ports"], 1)
            self.assertEqual(parsed["provide_ports"], 2)

    def test_size_multiple_files_and_queued_port_and_upgrade_v12(self) -> None:
        node = NodeParser().loads('APX/1.3\nN"Q"\nR"Events"S:Q[4]\nP"Out"C\n')
        sizes = calculate_node_sizes(node)
        # Queue len 4 -> 1-byte length prefix + 4 * 2 bytes = 9 bytes; 1 require port (.cin=2), 1 provide (.cout=2)
        self.assertEqual((sizes.in_data, sizes.out_data, sizes.cin, sizes.cout), (9, 1, 2, 2))
        self.assertGreater(sizes.apx, 0)
        self.assertGreater(sizes.apx_compressed, 0)
        self.assertGreater(sizes.apx_compressed_percent, 0.0)
        self.assertEqual(sizes.total, sizes.apx + 9 + 1 + 2 + 2)

        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "NodeA.apx"
            path_b = Path(tmp) / "NodeB.apx"
            path_a.write_text(SAMPLE_NODE_A, encoding="utf-8")
            path_b.write_text(SAMPLE_NODE_B, encoding="utf-8")

            stdout_multi = StringIO()
            with redirect_stdout(stdout_multi):
                rc_multi = size_main([str(path_a), str(path_b)])
            self.assertEqual(rc_multi, 0)
            blocks = stdout_multi.getvalue().strip().split("\n\n---\n\n")
            self.assertEqual(len(blocks), 2)
            self.assertTrue(blocks[0].startswith("NodeA.apx\n"))
            self.assertTrue(blocks[1].startswith("NodeB.apx\n"))

            stdout_multi_json = StringIO()
            with redirect_stdout(stdout_multi_json):
                rc_multi_json = size_main(["--json", str(path_a), str(path_b)])
            self.assertEqual(rc_multi_json, 0)
            parsed_multi = json.loads(stdout_multi_json.getvalue())
            self.assertIsInstance(parsed_multi, list)
            self.assertEqual([item["file"] for item in parsed_multi], ["NodeA.apx", "NodeB.apx"])

        stdout = StringIO()
        with patch.object(sys, "stdin", _FakeStdin(SAMPLE_V12_NODE)), redirect_stdout(stdout):
            rc = size_main(["--upgrade-v12"])
        self.assertEqual(rc, 0)
        self.assertIn("LegacyNode.apx\n", stdout.getvalue())
        self.assertIn("Uncompressed(.apx):", stdout.getvalue())
        self.assertIn("Compressed(.apx):", stdout.getvalue())
        self.assertIn("Input(.in):", stdout.getvalue())
        self.assertIn("Output(.out):", stdout.getvalue())
        self.assertIn("Input(.cin):", stdout.getvalue())
        self.assertIn("Output(.cout):", stdout.getvalue())

    def test_size_json_type_reference_styles(self) -> None:
        cases = [
            (
                'APX/1.3\nN"InlineOnly"\nP"Note"a[16]:="T[0]"\nR"Flag"b:=0\n',
                "none",
            ),
            (
                'APX/1.3\nN"ByName"\nT"A_t"C\nP"Out"T["A_t"]:=0\n',
                "name",
            ),
            (
                'APX/1.3\nN"ByIndex"\nT"A_t"C\nP"Out"T[0]:=0\n',
                "index",
            ),
            (
                'APX/1.3\nN"MixedRefs"\nT"A_t"C\nT"B_t"{"a"T[0]}\nP"Out"T["B_t"]:={0}\n',
                "mixed",
            ),
        ]
        for apx_text, expected_style in cases:
            stdout = StringIO()
            with patch.object(sys, "stdin", _FakeStdin(apx_text)), redirect_stdout(stdout):
                rc = size_main(["--json", "-"])
            self.assertEqual(rc, 0)
            parsed = json.loads(stdout.getvalue())
            self.assertEqual(parsed["type_references"], expected_style)

    def test_size_missing_file_returns_nonzero(self) -> None:
        stderr = StringIO()
        with redirect_stderr(stderr):
            rc = size_main(["/nonexistent/path/missing.apx"])
        self.assertEqual(rc, 1)
        self.assertIn("apx-size: error:", stderr.getvalue())


class TestApxTransformCli(unittest.TestCase):
    """Tests for apx-transform subcommands."""

    def test_join_multiple_files_and_single_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "NodeA.apx"
            path_b = Path(tmp) / "NodeB.apx"
            out_path = Path(tmp) / "Combined.apx"
            path_a.write_text(SAMPLE_NODE_A, encoding="utf-8")
            path_b.write_text(SAMPLE_NODE_B, encoding="utf-8")

            rc = transform_main(["join", str(path_a), str(path_b), "-n", "Combined", "-o", str(out_path)])
            self.assertEqual(rc, 0)
            merged = NodeParser().loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(merged.name, "Combined")
            self.assertEqual(
                [p.name for p in merged.provide_ports],
                ["AmbientTemp", "VehiclePos", "VehicleSpeed"],
            )
            self.assertEqual(
                [p.name for p in merged.require_ports],
                ["Ignition", "MaxSpeed"],
            )

            # Single file join defaults name and writes to stdout
            stdout = StringIO()
            with redirect_stdout(stdout):
                rc_single = transform_main(["join", str(path_a), "--mirror", "--compact"])
            self.assertEqual(rc_single, 0)
            self.assertIn('N"NodeA"', stdout.getvalue())
            self.assertIn('P"Ignition"b:=0', stdout.getvalue())
            self.assertIn('R"VehicleSpeed"T[2]:=0', stdout.getvalue())

    def test_join_multiple_without_name_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path_a = Path(tmp) / "NodeA.apx"
            path_b = Path(tmp) / "NodeB.apx"
            path_a.write_text(SAMPLE_NODE_A, encoding="utf-8")
            path_b.write_text(SAMPLE_NODE_B, encoding="utf-8")
            stderr = StringIO()
            with redirect_stderr(stderr):
                rc = transform_main(["join", str(path_a), str(path_b)])
            self.assertEqual(rc, 1)
            self.assertIn("--name is required", stderr.getvalue())

    def test_split_with_port_file_head_tail_and_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_path = Path(tmp) / "NodeA.apx"
            list_path = Path(tmp) / "ports.txt"
            head_path = Path(tmp) / "PosHead.apx"
            tail_path = Path(tmp) / "RestTail.apx"
            src_path.write_text(SAMPLE_NODE_A, encoding="utf-8")
            list_path.write_text("# Positions only\nVehiclePos # keep transitive Coord_t\n", encoding="utf-8")

            rc = transform_main([
                "split",
                str(src_path),
                "--file",
                str(list_path),
                "--head",
                str(head_path),
                "--tail",
                str(tail_path),
                "--mirror",
            ])
            self.assertEqual(rc, 0)

            head = NodeParser().loads(head_path.read_text(encoding="utf-8"))
            tail = NodeParser().loads(tail_path.read_text(encoding="utf-8"))
            self.assertEqual(head.name, "PosHead")
            self.assertEqual([dt.name for dt in head.data_types], ["Coord_t", "Pos_t"])
            self.assertEqual(head.provide_ports, [])
            self.assertEqual([p.name for p in head.require_ports], ["VehiclePos"])

            self.assertEqual(tail.name, "RestTail")
            self.assertEqual([dt.name for dt in tail.data_types], ["Speed_t"])
            self.assertEqual([p.name for p in tail.provide_ports], ["Ignition"])
            self.assertEqual([p.name for p in tail.require_ports], ["VehicleSpeed"])

    def test_split_stdout_and_strict_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            src_path = Path(tmp) / "NodeA.apx"
            src_path.write_text(SAMPLE_NODE_A, encoding="utf-8")

            stdout = StringIO()
            with redirect_stdout(stdout):
                rc = transform_main(["split", str(src_path), "VehicleSpeed", "--head-name", "SpeedOnly"])
            self.assertEqual(rc, 0)
            text = stdout.getvalue()
            self.assertIn('N"SpeedOnly"', text)
            self.assertIn('T"Speed_t"', text)
            self.assertNotIn('T"Coord_t"', text)

            stderr = StringIO()
            with redirect_stderr(stderr):
                rc_err = transform_main(["split", str(src_path), "NonExistent", "--strict"])
            self.assertEqual(rc_err, 1)
            self.assertIn("Unknown port name", stderr.getvalue())

    def test_mirror_pipe_and_in_place(self) -> None:
        stdout = StringIO()
        with patch.object(sys, "stdin", _FakeStdin(SAMPLE_NODE_A)), redirect_stdout(stdout):
            rc = transform_main(["mirror", "-n", "PeerA"])
        self.assertEqual(rc, 0)
        mirrored = NodeParser().loads(stdout.getvalue())
        self.assertEqual(mirrored.name, "PeerA")
        self.assertEqual([p.name for p in mirrored.provide_ports], ["Ignition"])
        self.assertEqual([p.name for p in mirrored.require_ports], ["VehiclePos", "VehicleSpeed"])

        with tempfile.TemporaryDirectory() as tmp:
            apx_path = Path(tmp) / "NodeA.apx"
            apx_path.write_text(SAMPLE_NODE_A, encoding="utf-8")
            rc_inplace = transform_main(["mirror", str(apx_path)])
            self.assertEqual(rc_inplace, 0)
            in_place = NodeParser().loads(apx_path.read_text(encoding="utf-8"))
            self.assertEqual([p.name for p in in_place.provide_ports], ["Ignition"])

    def test_compact_and_normalize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            apx_path = Path(tmp) / "NodeA.apx"
            compact_path = Path(tmp) / "NodeA_compact.apx"
            norm_path = Path(tmp) / "NodeA_norm.apx"
            apx_path.write_text(SAMPLE_NODE_A, encoding="utf-8")

            rc_c = transform_main(["compact", str(apx_path), "-o", str(compact_path)])
            self.assertEqual(rc_c, 0)
            compact_text = compact_path.read_text(encoding="utf-8")
            self.assertIn("T[2]", compact_text)
            self.assertNotIn('T["Speed_t"]', compact_text)

            rc_n = transform_main(["normalize", str(compact_path), "-o", str(norm_path)])
            self.assertEqual(rc_n, 0)
            norm_text = norm_path.read_text(encoding="utf-8")
            self.assertIn('T["Speed_t"]', norm_text)
            self.assertNotIn("T[2]", norm_text)

            stdout_cm = StringIO()
            with redirect_stdout(stdout_cm):
                rc_cm = transform_main(["compact", "--mirror", str(apx_path), "-o", "-"])
            self.assertEqual(rc_cm, 0)
            self.assertIn('P"Ignition"b:=0', stdout_cm.getvalue())
            self.assertIn('R"VehicleSpeed"T[2]:=0', stdout_cm.getvalue())

            stdout_nm = StringIO()
            with redirect_stdout(stdout_nm):
                rc_nm = transform_main(["normalize", "--mirror", str(compact_path), "-o", "-"])
            self.assertEqual(rc_nm, 0)
            self.assertIn('P"Ignition"b:=0', stdout_nm.getvalue())
            self.assertIn('R"VehicleSpeed"T["Speed_t"]:=0', stdout_nm.getvalue())

    def test_upgrade_check_and_convert(self) -> None:
        stdout_ok = StringIO()
        with patch.object(sys, "stdin", _FakeStdin(SAMPLE_V12_NODE)), redirect_stdout(stdout_ok):
            rc_check_ok = transform_main(["upgrade", "--check"])
        self.assertEqual(rc_check_ok, 0)

        stdout_bad = StringIO()
        with patch.object(sys, "stdin", _FakeStdin(SAMPLE_BLOCKING_V12_NODE)), redirect_stdout(stdout_bad):
            rc_check_bad = transform_main(["upgrade", "--check"])
        self.assertEqual(rc_check_bad, 1)

        stdout_up = StringIO()
        with patch.object(sys, "stdin", _FakeStdin(SAMPLE_V12_NODE)), redirect_stdout(stdout_up):
            rc_up = transform_main(["upgrade"])
        self.assertEqual(rc_up, 0)
        self.assertIn("APX/1.3", stdout_up.getvalue())
        self.assertIn('P"VehicleSpeed"T["Speed_t"]:=0', stdout_up.getvalue())

    def test_batch_multi_file_upgrade_and_normalize(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "Node1.apx"
            p2 = Path(tmp) / "Node2.apx"
            p1.write_text(SAMPLE_V12_NODE, encoding="utf-8")
            p2.write_text(SAMPLE_V12_NODE.replace("LegacyNode", "LegacyNode2"), encoding="utf-8")

            # Batch upgrade in-place
            rc = transform_main(["upgrade", str(p1), str(p2)])
            self.assertEqual(rc, 0)
            self.assertIn("APX/1.3", p1.read_text(encoding="utf-8"))
            self.assertIn("APX/1.3", p2.read_text(encoding="utf-8"))

            # Batch compact then batch normalize in-place
            self.assertEqual(transform_main(["compact", str(p1), str(p2)]), 0)
            self.assertIn("T[0]", p1.read_text(encoding="utf-8"))
            self.assertIn("T[0]", p2.read_text(encoding="utf-8"))
            self.assertEqual(transform_main(["normalize", str(p1), str(p2)]), 0)
            self.assertIn('T["Speed_t"]', p1.read_text(encoding="utf-8"))
            self.assertIn('T["Speed_t"]', p2.read_text(encoding="utf-8"))

            # Reject -o when multiple inputs are supplied
            stderr = StringIO()
            with redirect_stderr(stderr):
                rc_err = transform_main(["normalize", str(p1), str(p2), "-o", str(Path(tmp) / "out.apx")])
            self.assertEqual(rc_err, 1)
            self.assertIn("-o/--output cannot be used", stderr.getvalue())

            # Batch upgrade --check returns 1 if any file has blocking v1.2 issues
            p_bad = Path(tmp) / "Bad.apx"
            p_bad.write_text(SAMPLE_BLOCKING_V12_NODE, encoding="utf-8")
            stdout_chk = StringIO()
            with redirect_stdout(stdout_chk):
                rc_chk = transform_main(["upgrade", "--check", str(p1), str(p_bad)])
            self.assertEqual(rc_chk, 1)
            self.assertIn(str(p_bad), stdout_chk.getvalue())


if __name__ == "__main__":
    unittest.main()
