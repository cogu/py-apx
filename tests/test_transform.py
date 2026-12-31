"""Unit tests for apx.transform node transformation helpers."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import apx
from apx.parser import NodeParser
from apx.transform import (
    collect_referenced_data_types,
    join_nodes,
    mirror_node,
    parse_port_name_list,
    split_node,
)
from apx.writer import Writer


SAMPLE_NODE_TEXT = """\
APX/1.3
N"VehicleController"
T"Coord2D_t"{"x"l"y"l}
T"VehiclePosition_t"{"pos"T["Coord2D_t"]"heading"S(0,359)}
T"Speed_t"S(0,250)
T"Mode_t"C(0,2):VT("OFF", "AUTO", "MANUAL")
T"Unused_t"C
P"VehicleSpeed"T["Speed_t"]:=0
P"VehiclePosition"T["VehiclePosition_t"]:={{0, 0}, 0}
R"DriveMode"T["Mode_t"]:=0
R"CommandQueue"C:Q[4]
"""


class TestParsePortNameList(unittest.TestCase):
    """Tests for parse_port_name_list."""

    def test_strips_comments_blank_lines_and_deduplicates(self) -> None:
        text = """
        # Heading comment
        VehicleSpeed
          DriveMode   # inline comment

        VehicleSpeed
        # only comment
        CommandQueue
        """
        self.assertEqual(
            parse_port_name_list(text),
            ["VehicleSpeed", "DriveMode", "CommandQueue"],
        )


class TestMirrorNode(unittest.TestCase):
    """Tests for mirror_node."""

    def test_mirror_inverts_ports_and_preserves_types_and_attributes(self) -> None:
        original = NodeParser().loads(SAMPLE_NODE_TEXT, sort=True)
        mirrored = mirror_node(original)

        self.assertEqual(mirrored.name, "VehicleController")
        self.assertEqual(
            [p.name for p in mirrored.provide_ports],
            ["CommandQueue", "DriveMode"],
        )
        self.assertEqual(
            [p.name for p in mirrored.require_ports],
            ["VehiclePosition", "VehicleSpeed"],
        )
        self.assertEqual(
            [dt.name for dt in mirrored.data_types],
            [dt.name for dt in original.data_types],
        )
        cmd_port = mirrored.port_map["CommandQueue"]
        self.assertEqual(cmd_port.queue_len, 4)

    def test_mirror_rename_and_double_mirror_roundtrip(self) -> None:
        original = NodeParser().loads(SAMPLE_NODE_TEXT, sort=True)
        mirrored = mirror_node(original, name="VehiclePeer")
        self.assertEqual(mirrored.name, "VehiclePeer")

        roundtrip = mirror_node(mirrored, name="VehicleController")
        writer = Writer(compact=False)
        self.assertEqual(writer.write_str(roundtrip), writer.write_str(original))

    def test_mirror_accepts_base_node_and_string(self) -> None:
        base_node = apx.Node("Sensor")
        base_node.append(apx.ProvidePort("Temp", "s", "=20"))
        base_node.append(apx.RequirePort("Enable", "b", "=1"))

        from_base = mirror_node(base_node)
        self.assertEqual([p.name for p in from_base.provide_ports], ["Enable"])
        self.assertEqual([p.name for p in from_base.require_ports], ["Temp"])

        from_str = mirror_node(SAMPLE_NODE_TEXT, name="Peer")
        self.assertEqual(from_str.name, "Peer")
        self.assertEqual(len(from_str.provide_ports), 2)
        self.assertEqual(len(from_str.require_ports), 2)

    def test_mirror_preserves_order_when_sort_false(self) -> None:
        apx_text = (
            'APX/1.3\n'
            'N"OrderTest"\n'
            'P"Zeta"C\n'
            'P"Alpha"C\n'
            'R"Omega"S\n'
            'R"Beta"S\n'
        )
        mirrored = mirror_node(apx_text, sort=False)
        self.assertEqual([p.name for p in mirrored.provide_ports], ["Omega", "Beta"])
        self.assertEqual([p.name for p in mirrored.require_ports], ["Zeta", "Alpha"])

    def test_mirror_invalid_name_raises(self) -> None:
        with self.assertRaises(ValueError):
            mirror_node(SAMPLE_NODE_TEXT, name="Bad-Name")


class TestJoinNodes(unittest.TestCase):
    """Tests for join_nodes."""

    def test_join_merges_nodes_and_deduplicates_identical_types(self) -> None:
        node_a = (
            'APX/1.3\n'
            'N"NodeA"\n'
            'T"Speed_t"S(0,250)\n'
            'P"VehicleSpeed"T[0]:=0\n'
            'R"Ignition"b:=0\n'
        )
        node_b = (
            'APX/1.3\n'
            'N"NodeB"\n'
            'T"Speed_t"S(0,250)\n'
            'T"Temp_t"s(-40,125)\n'
            'P"AmbientTemp"T["Temp_t"]:=20\n'
            'R"MaxSpeed"T["Speed_t"]:=250\n'
        )
        merged = join_nodes([node_a, node_b], name="Combined")
        self.assertEqual(merged.name, "Combined")
        self.assertEqual([dt.name for dt in merged.data_types], ["Speed_t", "Temp_t"])
        self.assertEqual(
            [p.name for p in merged.provide_ports],
            ["AmbientTemp", "VehicleSpeed"],
        )
        self.assertEqual(
            [p.name for p in merged.require_ports],
            ["Ignition", "MaxSpeed"],
        )

    def test_join_single_node_defaults_name_and_supports_mirror(self) -> None:
        joined = join_nodes([SAMPLE_NODE_TEXT], mirror=True)
        self.assertEqual(joined.name, "VehicleController")
        self.assertEqual(
            [p.name for p in joined.provide_ports],
            ["CommandQueue", "DriveMode"],
        )
        self.assertEqual(
            [p.name for p in joined.require_ports],
            ["VehiclePosition", "VehicleSpeed"],
        )

    def test_join_conflicting_datatype_raises(self) -> None:
        node_a = 'APX/1.3\nN"A"\nT"Speed_t"S(0,250)\nP"SigA"T["Speed_t"]\n'
        node_b = 'APX/1.3\nN"B"\nT"Speed_t"S(0,300)\nP"SigB"T["Speed_t"]\n'
        with self.assertRaisesRegex(ValueError, "Conflicting DataType definition for 'Speed_t'"):
            join_nodes([node_a, node_b], name="Merged")

    def test_join_duplicate_port_same_or_opposite_direction_raises(self) -> None:
        node_a = 'APX/1.3\nN"A"\nP"Shared"C\n'
        node_b = 'APX/1.3\nN"B"\nP"Shared"C\n'
        with self.assertRaisesRegex(ValueError, "Duplicate port name 'Shared'"):
            join_nodes([node_a, node_b], name="Merged")

        node_c = 'APX/1.3\nN"C"\nR"Shared"C\n'
        with self.assertRaisesRegex(ValueError, "Duplicate port name 'Shared'"):
            join_nodes([node_a, node_c], name="Merged")

    def test_join_empty_sequence_raises(self) -> None:
        with self.assertRaises(ValueError):
            join_nodes([], name="Empty")


class TestSplitNode(unittest.TestCase):
    """Tests for split_node and collect_referenced_data_types."""

    def test_split_head_and_tail_prunes_unused_types_and_keeps_transitive_deps(self) -> None:
        head, tail = split_node(
            SAMPLE_NODE_TEXT,
            ["VehiclePosition"],
            head_name="PosNode",
            tail_name="RestNode",
        )
        self.assertIsNotNone(tail)
        assert tail is not None

        self.assertEqual(head.name, "PosNode")
        self.assertEqual([p.name for p in head.provide_ports], ["VehiclePosition"])
        self.assertEqual(head.require_ports, [])
        # VehiclePosition -> VehiclePosition_t -> Coord2D_t; Speed_t, Mode_t, Unused_t pruned
        self.assertEqual([dt.name for dt in head.data_types], ["Coord2D_t", "VehiclePosition_t"])

        self.assertEqual(tail.name, "RestNode")
        self.assertEqual([p.name for p in tail.provide_ports], ["VehicleSpeed"])
        self.assertEqual([p.name for p in tail.require_ports], ["CommandQueue", "DriveMode"])
        # Tail keeps Speed_t and Mode_t, prunes Coord2D_t, VehiclePosition_t, Unused_t
        self.assertEqual([dt.name for dt in tail.data_types], ["Mode_t", "Speed_t"])

    def test_split_head_only_returns_none_tail(self) -> None:
        head, tail = split_node(SAMPLE_NODE_TEXT, ["DriveMode"], head_name="ModeOnly")
        self.assertIsNone(tail)
        self.assertEqual(head.name, "ModeOnly")
        self.assertEqual(head.provide_ports, [])
        self.assertEqual([p.name for p in head.require_ports], ["DriveMode"])
        self.assertEqual([dt.name for dt in head.data_types], ["Mode_t"])

    def test_split_mirror_inverts_both_head_and_tail(self) -> None:
        head, tail = split_node(
            SAMPLE_NODE_TEXT,
            ["VehicleSpeed", "DriveMode"],
            head_name="HeadPeer",
            tail_name="TailPeer",
            mirror=True,
        )
        assert tail is not None
        self.assertEqual([p.name for p in head.provide_ports], ["DriveMode"])
        self.assertEqual([p.name for p in head.require_ports], ["VehicleSpeed"])
        self.assertEqual([p.name for p in tail.provide_ports], ["CommandQueue"])
        self.assertEqual([p.name for p in tail.require_ports], ["VehiclePosition"])

    def test_split_strict_raises_on_unknown_port(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unknown port name.*MissingPort"):
            split_node(SAMPLE_NODE_TEXT, ["VehicleSpeed", "MissingPort"], strict=True)

        # Default non-strict silently ignores unknown ports (matching v0.4 apx_split)
        head, tail = split_node(SAMPLE_NODE_TEXT, ["VehicleSpeed", "MissingPort"])
        self.assertIsNone(tail)
        self.assertEqual([p.name for p in head.provide_ports], ["VehicleSpeed"])

    def test_split_preserves_requested_order_when_sort_false(self) -> None:
        apx_text = (
            'APX/1.3\n'
            'N"Src"\n'
            'P"Alpha"C\n'
            'P"Beta"C\n'
            'P"Gamma"C\n'
        )
        head, tail = split_node(
            apx_text,
            ["Gamma", "Alpha"],
            head_name="H",
            tail_name="T",
            sort=False,
        )
        assert tail is not None
        self.assertEqual([p.name for p in head.provide_ports], ["Gamma", "Alpha"])
        self.assertEqual([p.name for p in tail.provide_ports], ["Beta"])

    def test_collect_referenced_data_types_handles_index_refs(self) -> None:
        apx_text = (
            'APX/1.3\n'
            'N"Compact"\n'
            'T"Inner_t"S\n'
            'T"Outer_t"{"a"T[0]}\n'
            'T"Spare_t"C\n'
            'P"Out"T[1]\n'
        )
        node = NodeParser().loads(apx_text, sort=False)
        used = collect_referenced_data_types(node, [node.port_map["Out"]])
        self.assertEqual([dt.name for dt in used], ["Inner_t", "Outer_t"])


if __name__ == "__main__":
    unittest.main()
