#!/usr/bin/env python3
"""Minimal APX client example in Python (SimpleClient).

Mirrors c-apx's simple_client example with two ports:
  - R"VehicleSpeed"S:=0     (require port, uint16)
  - P"IsVehicleMoving"b:=0  (provide port, bool)

Whenever VehicleSpeed changes, the client checks whether speed > 0 and
updates IsVehicleMoving only when the boolean value actually changes
(on-change transmission).

Run against a live APX server:
  python examples/simple_client.py --connect /tmp/apx.socket
  python examples/simple_client.py --connect 127.0.0.1:5000 --reconnect

Run with no arguments for a self-contained in-memory demonstration:
  python examples/simple_client.py
"""
from __future__ import annotations

import argparse
import signal
import struct
import threading
import time

import apx
from apx.remotefile import (
    PORT_COUNT_ADDRESS_START,
    AcceptHeaderCmd,
    FileInfo,
    OpenFileCmd,
    PublishFileCmd,
)
from apx.transport import TestConnection

DEFAULT_TCP_PORT = 5000

NODE_DEFINITION = """\
APX/1.3
N"SimpleClient"
P"IsVehicleMoving"b:=0
R"VehicleSpeed"S:=0
"""


def build_simple_client() -> tuple[apx.Client, dict[str, bool]]:
    """Create a SimpleClient wired with per-port VehicleSpeed callback."""
    client = apx.Client(NODE_DEFINITION)
    state = {"is_vehicle_moving": False}

    def on_vehicle_speed(speed: int) -> None:
        print(f"[SimpleClient] VehicleSpeed = {speed}")
        moving = speed > 0
        if moving != state["is_vehicle_moving"]:
            state["is_vehicle_moving"] = moving
            client.write("IsVehicleMoving", moving)
            print(f"[SimpleClient] IsVehicleMoving -> {moving}")

    def on_speed_count(count: int) -> None:
        print(f"[SimpleClient] VehicleSpeed provider connections = {count}")

    client.set_port_callbacks({"VehicleSpeed": on_vehicle_speed})
    client.set_port_count_callbacks({"VehicleSpeed": on_speed_count})
    return client, state


def run_live(endpoint: str, reconnect: bool) -> None:
    """Connect SimpleClient to a live APX server over UNIX or TCP socket."""
    stop_event = threading.Event()
    client, _state = build_simple_client()

    client.on_connected(lambda: print("[SimpleClient] Connected to APX server"))

    def on_disconnected() -> None:
        print("[SimpleClient] Disconnected from APX server")
        if not reconnect:
            stop_event.set()

    client.on_disconnected(on_disconnected)
    client.on_error(lambda code, name: print(f"[SimpleClient] Error ({code}) on '{name}'"))

    def handle_signal(_signum: int, _frame: object) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    with client:
        if "/" in endpoint:
            print(f"Connecting to APX server via UNIX socket {endpoint}...")
            client.connect_unix(endpoint, reconnect=reconnect)
        else:
            if ":" in endpoint:
                host, port_str = endpoint.rsplit(":", 1)
                port = int(port_str)
            else:
                host, port = endpoint, DEFAULT_TCP_PORT
            print(f"Connecting to APX server via TCP {host}:{port}...")
            client.connect_tcp(host, port, reconnect=reconnect)

        while not stop_event.is_set():
            time.sleep(0.05)


def run_self_demo() -> None:
    """Run a quick self-contained demonstration using TestConnection."""
    client, _state = build_simple_client()
    conn = TestConnection()

    with client:
        client.connect(conn)
        conn.pop_sent_greeting()
        conn.receive_command(AcceptHeaderCmd(connection_id=1))
        pub_cmds = [conn.pop_next_command(), conn.pop_next_command()]
        for cmd in pub_cmds:
            if isinstance(cmd, PublishFileCmd):
                conn.receive_command(OpenFileCmd(address=cmd.file_info.address))
                conn.pop_next_message()

        # Simulate server announcing .cin and .in
        conn.receive_command(PublishFileCmd(FileInfo("SimpleClient.cin", 2, PORT_COUNT_ADDRESS_START)))
        conn.pop_next_command()
        conn.receive_command(PublishFileCmd(FileInfo("SimpleClient.in", 2, 0)))
        conn.pop_next_command()

        conn.receive_data(PORT_COUNT_ADDRESS_START, struct.pack("<H", 1))
        conn.receive_data(0, struct.pack("<H", 60))
        conn.receive_data(0, struct.pack("<H", 0))


def main() -> None:
    """CLI entry point for SimpleClient."""
    parser = argparse.ArgumentParser(description="Minimal APX Python client example (SimpleClient).")
    parser.add_argument(
        "-c",
        "--connect",
        default=None,
        help="APX server endpoint (UNIX socket path or host[:port]). Omit to run self-demo.",
    )
    parser.add_argument(
        "--reconnect",
        action="store_true",
        help="Automatically reconnect if the server disconnects.",
    )
    args = parser.parse_args()

    if args.connect:
        run_live(args.connect, reconnect=args.reconnect)
    else:
        run_self_demo()


if __name__ == "__main__":
    main()
