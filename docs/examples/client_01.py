"""Self-contained APX Client example demonstrating per-port callbacks and .cin/.cout counts."""
import struct

import apx
from apx.remotefile import (
    PORT_COUNT_ADDRESS_START,
    AcceptHeaderCmd,
    FileInfo,
    OpenFileCmd,
    PublishFileCmd,
)
from apx.transport import TestConnection

APX_TEXT = """\
APX/1.3
N"Dashboard"
P"AlertActive"b:=0
R"VehicleSpeed"S:=0
R"EngineRpm"S:=0
"""


def main() -> None:
    """Demonstrate Client creation, dict callbacks, port counts, and read/write."""
    with apx.Client(APX_TEXT) as client:
        def on_speed(speed: int) -> None:
            client.write("AlertActive", speed > 120)

        def on_rpm(rpm: int) -> None:
            print(f"EngineRpm updated: {rpm}")

        # Register 1-to-1 per-port callbacks (resolved internally to O(1) port IDs)
        client.set_port_callbacks({
            "VehicleSpeed": on_speed,
            "EngineRpm": on_rpm,
        })

        # Connect using an in-memory TestConnection
        conn = TestConnection()
        client.connect(conn)
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=1))
        pub_cmds = [conn.pop_next_command(), conn.pop_next_command()]
        for cmd in pub_cmds:
            if isinstance(cmd, PublishFileCmd):
                conn.receive_command(OpenFileCmd(address=cmd.file_info.address))
                conn.pop_next_message()

        # Server publishes .cin (2 require ports -> 4 bytes) and .in (EngineRpm + VehicleSpeed -> 4 bytes)
        conn.receive_command(PublishFileCmd(FileInfo("Dashboard.cin", 4, PORT_COUNT_ADDRESS_START)))
        conn.pop_next_command()
        conn.receive_command(PublishFileCmd(FileInfo("Dashboard.in", 4, 0)))
        conn.pop_next_command()

        conn.receive_data(PORT_COUNT_ADDRESS_START, struct.pack("<HH", 1, 1))
        assert client.is_port_connected("VehicleSpeed")

        # Coalesced update: EngineRpm = 3200, VehicleSpeed = 135 -> sets AlertActive = True
        conn.receive_data(0, struct.pack("<HH", 3200, 135))
        assert client.read("VehicleSpeed") == 135
        assert client.read("AlertActive") is True
        print("AlertActive:", client.read("AlertActive"))


if __name__ == "__main__":
    main()
