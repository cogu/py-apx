"""Unit tests for apx.Client over deterministic TestConnection."""
# pylint: disable=missing-class-docstring, missing-function-docstring
import os
import struct
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

import apx  # noqa: E402
from apx.base import Result  # noqa: E402
from apx.remotefile import (  # noqa: E402
    PORT_COUNT_ADDRESS_START,
    AcceptHeaderCmd,
    AddressHeader,
    FileInfo,
    Greeting,
    NackCmd,
    OpenFileCmd,
    PublishFileCmd,
)
from apx.transport import TestConnection  # noqa: E402

SIMPLE_CLIENT_APX = """\
APX/1.3
N"SimpleClient"
P"IsVehicleMoving"b:=0
R"VehicleSpeed"S:=0
"""

MULTI_SIGNAL_APX = """\
APX/1.3
N"Dashboard"
P"BacklightLevel"C:=50
R"VehicleSpeed"S:=0
R"EngineRpm"S:=0
R"Gear"C:=0
"""


class TestClient(unittest.TestCase):

    def _handshake_and_open_all(
        self,
        client: apx.Client,
        conn: TestConnection,
        connection_id: int = 1,
    ) -> dict[str, int]:
        """Complete RMFP/1.1 handshake and open client local files + publish server files."""
        client.connect(conn)
        self.assertEqual(conn.pop_sent_greeting(), Greeting(message_size=32))
        conn.receive_command(AcceptHeaderCmd(connection_id=connection_id))

        published: dict[str, int] = {}
        while True:
            cmd = conn.pop_next_command()
            if cmd is None:
                break
            assert isinstance(cmd, PublishFileCmd)
            published[cmd.file_info.name] = cmd.file_info.address

        # Open client's .apx and .out files
        assert client.node is not None
        for name in (f"{client.node.name}.apx", f"{client.node.name}.out"):
            if name in published:
                conn.receive_command(OpenFileCmd(address=published[name]))
                conn.pop_next_message()  # consume initial snapshot

        # Server publishes .cout, .cin, .in
        server_addrs: dict[str, int] = {}
        if client.node.node_data.cout_size > 0:
            addr = PORT_COUNT_ADDRESS_START
            cout_info = FileInfo(
                name=f"{client.node.name}.cout",
                size=client.node.node_data.cout_size,
                address=addr,
            )
            conn.receive_command(PublishFileCmd(cout_info))
            self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=addr))
            server_addrs["cout"] = addr

        if client.node.node_data.cin_size > 0:
            addr = PORT_COUNT_ADDRESS_START + 0x400
            cin_info = FileInfo(
                name=f"{client.node.name}.cin",
                size=client.node.node_data.cin_size,
                address=addr,
            )
            conn.receive_command(PublishFileCmd(cin_info))
            self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=addr))
            server_addrs["cin"] = addr

        if client.node.node_data.in_size > 0:
            addr = 0x00000000
            in_info = FileInfo(
                name=f"{client.node.name}.in",
                size=client.node.node_data.in_size,
                address=addr,
            )
            conn.receive_command(PublishFileCmd(in_info))
            self.assertEqual(conn.pop_next_command(), OpenFileCmd(address=addr))
            server_addrs["in"] = addr

        server_addrs["out"] = published.get(f"{client.node.name}.out", -1)
        return server_addrs

    def test_simple_client_reactive_per_port_callback(self):
        conn = TestConnection()
        moving_state = False

        with apx.Client(SIMPLE_CLIENT_APX) as client:
            @client.on_port("VehicleSpeed")
            def on_speed(speed: int) -> None:
                nonlocal moving_state
                moving = speed > 0
                if moving != moving_state:
                    moving_state = moving
                    client.write("IsVehicleMoving", moving)

            addrs = self._handshake_and_open_all(client, conn, connection_id=7)
            self.assertTrue(client.is_connected)
            self.assertEqual(client.connection_id, 7)

            # Speed changes from 0 -> 120 => IsVehicleMoving -> True
            conn.receive_data(addrs["in"], struct.pack("<H", 120))
            self.assertEqual(client.read("VehicleSpeed"), 120)
            self.assertIs(client.read("IsVehicleMoving"), True)
            self.assertEqual(conn.pop_next_message(), (AddressHeader(addrs["out"]), b"\x01"))

            # Speed changes from 120 -> 200 => still moving, no duplicate write
            conn.receive_data(addrs["in"], struct.pack("<H", 200))
            self.assertIsNone(conn.pop_next_message())

            # Speed drops to 0 => IsVehicleMoving -> False
            conn.receive_data(addrs["in"], struct.pack("<H", 0))
            self.assertIs(client.read("IsVehicleMoving"), False)
            self.assertEqual(conn.pop_next_message(), (AddressHeader(addrs["out"]), b"\x00"))

    def test_dict_port_callbacks_catch_all_and_identifiers(self):
        conn = TestConnection()
        rpm_updates: list[int] = []
        gear_updates: list[int] = []
        all_updates: list[tuple[str, object]] = []

        with apx.Client(MULTI_SIGNAL_APX) as client:
            client.set_port_callbacks({
                "EngineRpm": rpm_updates.append,
                "Gear": gear_updates.append,
            })
            client.on_data(lambda port, val: all_updates.append((port.name, val)))

            # Invalid port name or provide port rejected up front
            with self.assertRaises(KeyError):
                client.set_port_callbacks({"DoesNotExist": lambda _v: None})
            with self.assertRaises(ValueError):
                client.set_port_callbacks({"BacklightLevel": lambda _v: None})

            addrs = self._handshake_and_open_all(client, conn)

            # Declared require ports in Dashboard: VehicleSpeed (0, 2B), EngineRpm (2, 2B), Gear (4, 1B)
            conn.receive_data(addrs["in"], struct.pack("<HHB", 80, 2500, 4))
            self.assertEqual(rpm_updates, [2500])
            self.assertEqual(gear_updates, [4])
            self.assertEqual(all_updates, [("VehicleSpeed", 80), ("EngineRpm", 2500), ("Gear", 4)])

            # Read/write via str, PortInstance, model.Port, and int port_id
            backlight_port = client.find("BacklightLevel")
            speed_port = client.find("VehicleSpeed")
            assert backlight_port is not None and speed_port is not None

            self.assertEqual(client.read(speed_port), 80)
            self.assertEqual(client.read(speed_port.model_port), 80)
            self.assertEqual(client.read(0), 80)  # require port_id 0 = VehicleSpeed

            client.write(backlight_port, 75)
            self.assertEqual(client.read("BacklightLevel"), 75)
            self.assertEqual(conn.pop_next_message(), (AddressHeader(addrs["out"]), b"\x4b"))

            client.write(0, 90)  # provide port_id 0 = BacklightLevel
            self.assertEqual(client.read(backlight_port), 90)
            self.assertEqual(conn.pop_next_message(), (AddressHeader(addrs["out"]), b"\x5a"))

    def test_port_counts_callbacks_and_wait_for_port(self):
        conn = TestConnection()
        speed_counts: list[int] = []
        moving_counts: list[int] = []
        global_counts: list[tuple[str, int]] = []

        with apx.Client(SIMPLE_CLIENT_APX) as client:
            client.set_port_count_callbacks({"VehicleSpeed": speed_counts.append})
            client.on_port_count("IsVehicleMoving", moving_counts.append)
            client.on_port_count(lambda port, cnt: global_counts.append((port.name, cnt)))

            addrs = self._handshake_and_open_all(client, conn)
            self.assertEqual(client.get_port_count("VehicleSpeed"), 0)
            self.assertFalse(client.is_port_connected("VehicleSpeed"))

            # Timeout returns False promptly when count stays 0
            self.assertFalse(client.wait_for_port("VehicleSpeed", timeout=0.05))

            # Deliver .cin = 1 from background thread -> wait_for_port unblocks with True
            def deliver_count() -> None:
                time.sleep(0.03)
                conn.receive_data(addrs["cin"], struct.pack("<H", 1))
                conn.receive_data(addrs["cout"], struct.pack("<H", 3))

            t = threading.Thread(target=deliver_count, daemon=True)
            t.start()
            self.assertTrue(client.wait_for_port("VehicleSpeed", timeout=2.0))
            t.join(timeout=2.0)

            self.assertTrue(client.is_port_connected("VehicleSpeed"))
            self.assertEqual(client.get_port_count("IsVehicleMoving"), 3)
            self.assertEqual(speed_counts, [1])
            self.assertEqual(moving_counts, [3])
            self.assertEqual(global_counts, [("VehicleSpeed", 1), ("IsVehicleMoving", 3)])

    def test_lifecycle_callbacks_nack_and_wait_unblocks_on_disconnect(self):
        conn = TestConnection()
        events: list[str] = []
        errors: list[tuple[int, str]] = []

        client = apx.Client(SIMPLE_CLIENT_APX)
        client.on_connected(lambda: events.append("connected"))
        client.on_disconnected(lambda: events.append("disconnected"))
        client.on_error(lambda code, name: errors.append((code, name)))

        self._handshake_and_open_all(client, conn, connection_id=5)
        self.assertEqual(events, ["connected"])
        self.assertTrue(client.wait_connected(timeout=1.0))

        # Server NACK forwarded to on_error
        conn.receive_command(NackCmd(error_code=Result.PARSE_ERROR.value, name="SimpleClient"))
        self.assertEqual(errors, [(Result.PARSE_ERROR.value, "SimpleClient")])

        # wait_for_port must wake up immediately (not hang!) if connection drops
        wait_result: list[bool] = []

        def waiter() -> None:
            wait_result.append(client.wait_for_port("VehicleSpeed", timeout=10.0))

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.03)

        t0 = time.monotonic()
        conn.simulate_disconnect()
        t.join(timeout=2.0)
        elapsed = time.monotonic() - t0

        self.assertLess(elapsed, 1.0)
        self.assertEqual(wait_result, [False])
        self.assertEqual(events, ["connected", "disconnected"])
        self.assertFalse(client.is_connected)

        # Reconnect restarts handshake and fires connected again
        conn.reconnect()
        self.assertEqual(conn.pop_sent_greeting(), Greeting(message_size=32))
        conn.receive_command(AcceptHeaderCmd(connection_id=6))
        self.assertEqual(events, ["connected", "disconnected", "connected"])
        self.assertTrue(client.is_connected)
        self.assertEqual(client.connection_id, 6)

        client.stop()

    def test_create_from_base_node(self):
        base_node = apx.Node("BaseClient")
        base_node.append(apx.ProvidePort("OutVal", "C", "=7"))
        base_node.append(apx.RequirePort("InVal", "C", "=3"))

        with apx.Client(base_node) as client:
            self.assertEqual(client.read("OutVal"), 7)
            self.assertEqual(client.read("InVal"), 3)


if __name__ == "__main__":
    unittest.main()
