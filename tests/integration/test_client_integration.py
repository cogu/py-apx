"""End-to-end pytest integration tests for py-apx Client against mock and real apx-server."""
from __future__ import annotations

import socket
import threading
import time

import pytest

import apx
from conftest import ServerHandle
from mock_server import wait_until

SIMPLE_CLIENT_APX = """\
APX/1.3
N"SimpleClient"
P"IsVehicleMoving"b:=0
R"VehicleSpeed"S:=0
"""

SPEED_PRODUCER_APX = """\
APX/1.3
N"SpeedProducer"
P"VehicleSpeed"S:=0
R"IsVehicleMoving"b:=0
"""

TEMP_PROVIDER_APX = """\
APX/1.3
N"TempSensor"
P"Temperature"s:=20
"""

TEMP_CONSUMER_A_APX = """\
APX/1.3
N"DisplayA"
R"Temperature"s:=0
"""

TEMP_CONSUMER_B_APX = """\
APX/1.3
N"DisplayB"
R"Temperature"s:=0
"""

RICH_PRODUCER_APX = """\
APX/1.3
N"RichProducer"
T"Point_T"{"x"s"y"s}
P"Counter"L:=0
P"Position"T["Point_T"]:={0,0}
P"City"A[16]:="Init"
"""

RICH_CONSUMER_APX = """\
APX/1.3
N"RichConsumer"
T"Point_T"{"x"s"y"s}
R"Counter"L:=0
R"Position"T["Point_T"]:={0,0}
R"City"A[16]:=""
"""


def _connect_client(
    client: apx.Client,
    server: ServerHandle,
    transport_kind: str,
    *,
    reconnect: bool = False,
    reconnect_interval: float = 0.05,
) -> None:
    if transport_kind == "tcp":
        client.connect_tcp(
            "127.0.0.1",
            server.tcp_port,
            reconnect=reconnect,
            reconnect_interval=reconnect_interval,
        )
    else:
        assert server.unix_path is not None
        client.connect_unix(
            server.unix_path,
            reconnect=reconnect,
            reconnect_interval=reconnect_interval,
        )


@pytest.mark.parametrize("transport_kind", ["tcp", "unix"])
def test_multi_client_signal_routing_and_cin_cout(apx_server: ServerHandle, transport_kind: str) -> None:
    if transport_kind == "unix" and not hasattr(socket, "AF_UNIX"):
        pytest.skip("UNIX domain sockets unavailable on this platform")

    moving_events: list[bool] = []
    moving_changed = threading.Event()
    simple_state = {"moving": False}

    with apx.Client(SIMPLE_CLIENT_APX) as simple_client, apx.Client(SPEED_PRODUCER_APX) as producer:
        @simple_client.on_port("VehicleSpeed")
        def on_speed(speed: int) -> None:
            moving = speed > 0
            if moving != simple_state["moving"]:
                simple_state["moving"] = moving
                simple_client.write("IsVehicleMoving", moving)

        @producer.on_port("IsVehicleMoving")
        def on_moving(moving: bool) -> None:
            moving_events.append(moving)
            moving_changed.set()

        _connect_client(simple_client, apx_server, transport_kind)
        _connect_client(producer, apx_server, transport_kind)

        assert simple_client.wait_connected(timeout=3.0)
        assert producer.wait_connected(timeout=3.0)

        # Wait for .cin / .cout connection counts to reflect peer wiring
        assert simple_client.wait_for_port("VehicleSpeed", min_count=1, timeout=3.0)
        assert simple_client.wait_for_port("IsVehicleMoving", min_count=1, timeout=3.0)
        assert producer.wait_for_port("VehicleSpeed", min_count=1, timeout=3.0)
        assert producer.wait_for_port("IsVehicleMoving", min_count=1, timeout=3.0)

        # Drive VehicleSpeed = 85 -> SimpleClient publishes IsVehicleMoving = True
        moving_changed.clear()
        producer.write("VehicleSpeed", 85)
        assert wait_until(lambda: producer.read("IsVehicleMoving") is True, timeout=3.0)
        assert simple_client.read("VehicleSpeed") == 85

        # Drive VehicleSpeed = 0 -> SimpleClient publishes IsVehicleMoving = False
        producer.write("VehicleSpeed", 0)
        assert wait_until(lambda: producer.read("IsVehicleMoving") is False, timeout=3.0)
        assert True in moving_events
        assert False in moving_events


def test_cin_cout_fanout_and_peer_leave(apx_server: ServerHandle) -> None:
    with apx.Client(TEMP_PROVIDER_APX) as provider:
        provider.connect_tcp("127.0.0.1", apx_server.tcp_port)
        assert provider.wait_connected(timeout=3.0)
        assert provider.get_port_count("Temperature") == 0

        consumer_a = apx.Client(TEMP_CONSUMER_A_APX)
        consumer_b = apx.Client(TEMP_CONSUMER_B_APX)
        try:
            consumer_a.connect_tcp("127.0.0.1", apx_server.tcp_port)
            assert consumer_a.wait_for_port("Temperature", min_count=1, timeout=3.0)
            assert provider.wait_for_port("Temperature", min_count=1, timeout=3.0)

            consumer_b.connect_tcp("127.0.0.1", apx_server.tcp_port)
            assert consumer_b.wait_for_port("Temperature", min_count=1, timeout=3.0)
            assert provider.wait_for_port("Temperature", min_count=2, timeout=3.0)

            # Both consumers receive updated Temperature
            provider.write("Temperature", -5)
            assert wait_until(lambda: consumer_a.read("Temperature") == -5, timeout=3.0)
            assert wait_until(lambda: consumer_b.read("Temperature") == -5, timeout=3.0)

            # Disconnect one consumer -> provider count drops 2 -> 1
            consumer_b.disconnect()
            assert wait_until(lambda: provider.get_port_count("Temperature") == 1, timeout=3.0)

            # Disconnect second consumer -> provider count drops 1 -> 0
            consumer_a.disconnect()
            assert wait_until(lambda: provider.get_port_count("Temperature") == 0, timeout=3.0)
        finally:
            consumer_a.disconnect()
            consumer_b.disconnect()


def test_complex_types_utf8_and_rapid_updates(apx_server: ServerHandle) -> None:
    received_counters: list[int] = []

    with apx.Client(RICH_PRODUCER_APX) as producer, apx.Client(RICH_CONSUMER_APX) as consumer:
        consumer.set_port_callbacks({"Counter": received_counters.append})

        producer.connect_tcp("127.0.0.1", apx_server.tcp_port)
        consumer.connect_tcp("127.0.0.1", apx_server.tcp_port)

        assert consumer.wait_for_port("Counter", min_count=1, timeout=3.0)
        assert consumer.wait_for_port("Position", min_count=1, timeout=3.0)
        assert consumer.wait_for_port("City", min_count=1, timeout=3.0)

        producer.write("Position", {"x": -120, "y": 340})
        producer.write("City", "Malmö")
        for i in range(1, 51):
            producer.write("Counter", i)

        assert wait_until(lambda: consumer.read("Counter") == 50, timeout=3.0)
        assert wait_until(lambda: consumer.read("Position") == {"x": -120, "y": 340}, timeout=3.0)
        assert wait_until(lambda: consumer.read("City") == "Malmö", timeout=3.0)
        assert received_counters[-1] == 50


def test_server_stop_notifies_disconnect_without_hanging(apx_server: ServerHandle) -> None:
    disconnected = threading.Event()
    wait_result: list[bool] = []

    with apx.Client(SIMPLE_CLIENT_APX) as client:
        client.on_disconnected(disconnected.set)
        client.connect_tcp("127.0.0.1", apx_server.tcp_port, reconnect=False)
        assert client.wait_connected(timeout=3.0)

        # Start a blocked wait_for_port in a background thread
        def waiter() -> None:
            wait_result.append(client.wait_for_port("VehicleSpeed", timeout=10.0))

        t = threading.Thread(target=waiter, daemon=True)
        t.start()
        time.sleep(0.05)

        t0 = time.monotonic()
        apx_server.stop()

        assert disconnected.wait(timeout=3.0)
        t.join(timeout=2.0)
        elapsed = time.monotonic() - t0
        assert elapsed < 2.0
        assert wait_result == [False]
        assert not client.is_connected


def test_auto_reconnect_recovers_nodes_and_routing_after_server_restart(apx_server: ServerHandle) -> None:
    reconnected_prod = threading.Event()
    reconnected_cons = threading.Event()
    prod_connects = 0
    cons_connects = 0

    with apx.Client(SPEED_PRODUCER_APX) as producer, apx.Client(SIMPLE_CLIENT_APX) as consumer:
        def on_prod_conn() -> None:
            nonlocal prod_connects
            prod_connects += 1
            if prod_connects >= 2:
                reconnected_prod.set()

        def on_cons_conn() -> None:
            nonlocal cons_connects
            cons_connects += 1
            if cons_connects >= 2:
                reconnected_cons.set()

        producer.on_connected(on_prod_conn)
        consumer.on_connected(on_cons_conn)

        producer.connect_tcp("127.0.0.1", apx_server.tcp_port, reconnect=True, reconnect_interval=0.05)
        consumer.connect_tcp("127.0.0.1", apx_server.tcp_port, reconnect=True, reconnect_interval=0.05)

        assert consumer.wait_for_port("VehicleSpeed", min_count=1, timeout=3.0)
        producer.write("VehicleSpeed", 42)
        assert wait_until(lambda: consumer.read("VehicleSpeed") == 42, timeout=3.0)

        # Restart the server -> counts drop to 0, then both clients auto-reconnect and re-publish
        apx_server.stop()
        assert wait_until(lambda: consumer.get_port_count("VehicleSpeed") == 0, timeout=3.0)

        apx_server.start()
        assert reconnected_prod.wait(timeout=4.0)
        assert reconnected_cons.wait(timeout=4.0)
        assert consumer.wait_for_port("VehicleSpeed", min_count=1, timeout=3.0)

        # Provide port value (42) was preserved on reconnect, and new updates flow again
        assert wait_until(lambda: consumer.read("VehicleSpeed") == 42, timeout=3.0)
        producer.write("VehicleSpeed", 130)
        assert wait_until(lambda: consumer.read("VehicleSpeed") == 130, timeout=3.0)
