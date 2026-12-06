"""Unit tests for apx.runtime (BytePortMap, NodeData, NodeInstance, NodeManager)."""
# pylint: disable=missing-class-docstring, missing-function-docstring
import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

import apx  # noqa: E402
from apx.exception import ValueRangeError, ValueTypeError  # noqa: E402
from apx.remotefile import (  # noqa: E402
    PORT_COUNT_ADDRESS_START,
    AcceptHeaderCmd,
    AddressHeader,
    FileInfo,
    FileManager,
    OpenFileCmd,
    PublishFileCmd,
    RevokeFileCmd,
)
from apx.runtime import BytePortMap, NodeInstance, NodeManager, PortInstance  # noqa: E402
from apx.transport import TestConnection  # noqa: E402

SIMPLE_CLIENT_APX = """\
APX/1.3
N"SimpleClient"
P"IsVehicleMoving"b:=0
R"VehicleSpeed"S:=0
"""

MULTI_PORT_APX = """\
APX/1.3
N"VehicleNode"
T"Point_T"{"x"s"y"s}
P"Counter"C(0,100):=5
P"Position"T["Point_T"]:={-10,20}
R"Speed"S:=120
R"Gear"C:=1
R"Label"A[8]:="Init"
"""


class TestBytePortMap(unittest.TestCase):

    def test_offsets_lookup_and_ranges(self):
        bpm = BytePortMap([2, 1, 4])
        self.assertEqual(bpm.total_size, 7)
        self.assertEqual(bpm.num_ports, 3)
        self.assertEqual([bpm.offset_of(i) for i in range(3)], [0, 2, 3])
        self.assertEqual([bpm.size_of(i) for i in range(3)], [2, 1, 4])

        # Single-byte lookups
        self.assertEqual(bpm.lookup(0), 0)
        self.assertEqual(bpm.lookup(1), 0)
        self.assertEqual(bpm.lookup(2), 1)
        self.assertEqual(bpm.lookup(3), 2)
        self.assertEqual(bpm.lookup(6), 2)
        self.assertIsNone(bpm.lookup(-1))
        self.assertIsNone(bpm.lookup(7))

        # Range lookups (single, partial, coalesced multi-port)
        self.assertEqual(bpm.lookup_range(0, 2), [0])
        self.assertEqual(bpm.lookup_range(2, 1), [1])
        self.assertEqual(bpm.lookup_range(1, 3), [0, 1, 2])
        self.assertEqual(bpm.lookup_range(0, 7), [0, 1, 2])
        self.assertEqual(bpm.lookup_range(3, 0), [])
        self.assertEqual(bpm.lookup_range(7, 2), [])


class TestNodeInstanceCompilation(unittest.TestCase):

    def test_compile_multi_port_node_and_init_values(self):
        parser = apx.parser.NodeParser()
        model_node = parser.loads(MULTI_PORT_APX)
        ni = NodeInstance(model_node)

        self.assertEqual(ni.name, "VehicleNode")
        # Sorted finalize order: Counter (1B), Position (4B) -> 5B
        self.assertEqual([p.name for p in ni.provide_ports], ["Counter", "Position"])
        self.assertEqual(ni.node_data.out_size, 5)
        self.assertEqual(ni.node_data.cout_size, 4)

        # Sorted finalize order: Gear (1B), Label (8B), Speed (2B) -> 11B
        self.assertEqual([p.name for p in ni.require_ports], ["Gear", "Label", "Speed"])
        self.assertEqual(ni.node_data.in_size, 11)
        self.assertEqual(ni.node_data.cin_size, 6)

        # Initial values unpacked via VM
        self.assertEqual(ni.read_port("Counter"), 5)
        self.assertEqual(ni.read_port("Position"), {"x": -10, "y": 20})
        self.assertEqual(ni.read_port("Gear"), 1)
        self.assertEqual(ni.read_port("Label"), "Init")
        self.assertEqual(ni.read_port("Speed"), 120)

        # Definition bytes are canonical APX/1.3 matching finalized port order
        apx_text = ni.node_data.definition_bytes.decode("utf-8")
        self.assertTrue(apx_text.startswith('APX/1.3\nN"VehicleNode"\n'))
        self.assertTrue(apx_text.endswith("\n"))

    def test_build_from_base_node_and_validation(self):
        base_node = apx.Node("SensorNode")
        base_node.append(apx.ProvidePort("Temp", "C(0,50)", "=10"))
        base_node.append(apx.RequirePort("Enable", "b", "=0"))

        ni = NodeInstance(base_node)
        self.assertEqual(ni.read_port("Temp"), 10)
        self.assertIs(ni.read_port("Enable"), False)

        # Valid write
        packed = ni.write_port("Temp", 25)
        self.assertEqual(packed, b"\x19")
        self.assertEqual(ni.read_port("Temp"), 25)

        # Out of range -> ValueRangeError
        with self.assertRaises(ValueRangeError):
            ni.write_port("Temp", 99)

        # Wrong type -> ValueTypeError
        with self.assertRaises(ValueTypeError):
            ni.write_port("Temp", "not-an-int")

        # Writing to require port raises ValueError
        with self.assertRaises(ValueError):
            ni.write_port("Enable", True)


class TestNodeManagerSession(unittest.TestCase):

    def _setup_session(self) -> tuple[NodeManager, FileManager, TestConnection]:
        conn = TestConnection(header_size=32)
        fm = FileManager(header_size=32)
        conn.attach_file_manager(fm)
        nm = NodeManager(fm)
        return nm, fm, conn

    def test_full_node_session_with_cin_cout_and_in_out(self):
        nm, fm, conn = self._setup_session()
        received_data: list[tuple[str, str, object]] = []
        count_changes: list[tuple[str, str, int]] = []

        nm.on_require_port_data = lambda ni, port, val: received_data.append((ni.name, port.name, val))
        nm.on_port_count_changed = lambda ni, port, cnt: count_changes.append((ni.name, port.name, cnt))

        ni = nm.build_node(SIMPLE_CLIENT_APX)
        speed_port = ni.find_require_port("VehicleSpeed")
        moving_port = ni.find_provide_port("IsVehicleMoving")
        assert speed_port is not None and moving_port is not None

        # Handshake -> publishes .out and .apx
        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=1))

        pub1 = conn.pop_next_command()
        pub2 = conn.pop_next_command()
        assert isinstance(pub1, PublishFileCmd) and isinstance(pub2, PublishFileCmd)
        published_by_name = {pub1.file_info.name: pub1.file_info, pub2.file_info.name: pub2.file_info}
        self.assertIn("SimpleClient.apx", published_by_name)
        self.assertIn("SimpleClient.out", published_by_name)

        # Server opens .apx -> client transmits complete definition bytes
        apx_addr = published_by_name["SimpleClient.apx"].address
        conn.receive_command(OpenFileCmd(address=apx_addr))
        msg_apx = conn.pop_next_message()
        self.assertEqual(msg_apx, (AddressHeader(apx_addr, more_bit=False), ni.node_data.definition_bytes))

        # Server opens .out -> client transmits initial snapshot (False -> 0x00)
        out_addr = published_by_name["SimpleClient.out"].address
        conn.receive_command(OpenFileCmd(address=out_addr))
        msg_out = conn.pop_next_message()
        self.assertEqual(msg_out, (AddressHeader(out_addr, more_bit=False), b"\x00"))

        # Server publishes .cout, .cin, .in in normative order -> client opens each
        cout_addr = PORT_COUNT_ADDRESS_START
        cin_addr = PORT_COUNT_ADDRESS_START + 0x400
        in_addr = 0x00000000
        conn.receive_command(PublishFileCmd(FileInfo(name="SimpleClient.cout", size=2, address=cout_addr)))
        self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=cout_addr))

        conn.receive_command(PublishFileCmd(FileInfo(name="SimpleClient.cin", size=2, address=cin_addr)))
        self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=cin_addr))

        conn.receive_command(PublishFileCmd(FileInfo(name="SimpleClient.in", size=2, address=in_addr)))
        self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=in_addr))

        # Initially counts are 0
        self.assertEqual(ni.get_port_count(moving_port), 0)
        self.assertFalse(ni.is_port_connected(moving_port))
        self.assertEqual(ni.get_port_count(speed_port), 0)
        self.assertFalse(ni.is_port_connected(speed_port))

        # Server sends .cout = [2] (2 consumers) and .cin = [1] (1 provider)
        conn.receive_data(cout_addr, struct.pack("<H", 2))
        conn.receive_data(cin_addr, struct.pack("<H", 1))
        self.assertEqual(ni.get_port_count(moving_port), 2)
        self.assertTrue(ni.is_port_connected(moving_port))
        self.assertEqual(ni.get_port_count(speed_port), 1)
        self.assertTrue(ni.is_port_connected(speed_port))
        self.assertEqual(
            count_changes,
            [
                ("SimpleClient", "IsVehicleMoving", 2),
                ("SimpleClient", "VehicleSpeed", 1),
            ],
        )

        # Duplicate identical count write must not trigger spurious callback
        conn.receive_data(cin_addr, struct.pack("<H", 1))
        self.assertEqual(len(count_changes), 2)

        # Server writes VehicleSpeed = 650 into .in -> unpacked & dispatched
        conn.receive_data(in_addr, struct.pack("<H", 650))
        self.assertEqual(ni.read_port(speed_port), 650)
        self.assertEqual(received_data, [("SimpleClient", "VehicleSpeed", 650)])

        # Client writes IsVehicleMoving = True -> delta write transmitted to .out
        ni.write_port(moving_port, True)
        self.assertEqual(conn.pop_next_message(), (AddressHeader(out_addr, more_bit=False), b"\x01"))
        self.assertIs(ni.read_port(moving_port), True)

        # Disconnect / session reset resets port counts to 0 and fires callbacks
        fm.reset_session()
        self.assertEqual(ni.get_port_count(moving_port), 0)
        self.assertEqual(ni.get_port_count(speed_port), 0)
        self.assertEqual(
            count_changes[2:],
            [
                ("SimpleClient", "IsVehicleMoving", 0),
                ("SimpleClient", "VehicleSpeed", 0),
            ],
        )

        # Reconnect preserves updated provide port value (True -> 0x01)
        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=2))
        conn.pop_next_command()
        conn.pop_next_command()
        conn.receive_command(OpenFileCmd(address=out_addr))
        self.assertEqual(conn.pop_next_message(), (AddressHeader(out_addr, more_bit=False), b"\x01"))

    def test_coalesced_multi_port_in_write_and_cout_revoke(self):
        nm, fm, conn = self._setup_session()
        received: list[tuple[str, object]] = []
        nm.on_require_port_data = lambda _ni, port, val: received.append((port.name, val))

        ni = nm.build_node(MULTI_PORT_APX)
        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=3))
        conn.pop_sent_frames()

        # Publish and open .in (Gear:1B @0, Label:8B @1, Speed:2B @9 -> 11B total)
        conn.receive_command(PublishFileCmd(FileInfo(name="VehicleNode.in", size=11, address=0)))
        conn.pop_next_command()

        # Coalesced write covering all 3 require ports at once
        payload = struct.pack("<B", 3) + b"Drive\x00\x00\x00" + struct.pack("<H", 88)
        conn.receive_data(0, payload)
        self.assertEqual(received, [("Gear", 3), ("Label", "Drive"), ("Speed", 88)])

        # Partial write covering only Speed (offset 9, size 2)
        received.clear()
        conn.receive_data(9, struct.pack("<H", 105))
        self.assertEqual(received, [("Speed", 105)])

        # Revoking .cin resets require counts
        counts: list[tuple[str, int]] = []
        nm.on_port_count_changed = lambda _ni, port, cnt: counts.append((port.name, cnt))
        cin_addr = PORT_COUNT_ADDRESS_START
        conn.receive_command(PublishFileCmd(FileInfo(name="VehicleNode.cin", size=6, address=cin_addr)))
        conn.pop_next_command()
        conn.receive_data(cin_addr, struct.pack("<HHH", 1, 0, 1))
        self.assertEqual(counts, [("Gear", 1), ("Speed", 1)])

        conn.receive_command(RevokeFileCmd(address=cin_addr))
        self.assertEqual(counts, [("Gear", 1), ("Speed", 1), ("Gear", 0), ("Speed", 0)])
        self.assertEqual(ni.get_port_count("Gear"), 0)
        self.assertEqual(ni.get_port_count("Speed"), 0)

    def test_require_only_node_omits_out_file_and_multi_node_support(self):
        nm, fm, conn = self._setup_session()
        req_only = nm.build_node('APX/1.3\nN"Consumer"\nR"Speed"S:=0\n')
        prov_only = nm.build_node('APX/1.3\nN"Producer"\nP"Speed"S:=0\n')

        self.assertIsNone(req_only.out_file)
        self.assertIsNotNone(prov_only.out_file)
        self.assertEqual(len(nm), 2)
        self.assertIs(nm.find_node("Consumer"), req_only)
        self.assertIsInstance(nm.find_port("Producer", "Speed"), PortInstance)

        # Duplicate node name rejected
        with self.assertRaises(ValueError):
            nm.build_node('APX/1.3\nN"Consumer"\nR"Other"C:=0\n')

        fm.start_handshake()
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=9))
        cmds = [conn.pop_next_command() for _ in range(3)]
        published_names = sorted(c.file_info.name for c in cmds if isinstance(c, PublishFileCmd))
        self.assertEqual(published_names, ["Consumer.apx", "Producer.apx", "Producer.out"])
        self.assertIsNone(conn.pop_next_command())


if __name__ == "__main__":
    unittest.main()
