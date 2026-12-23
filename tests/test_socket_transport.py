"""Unit tests for apx.transport.socket (TcpConnection, UnixConnection, reconnect)."""
# pylint: disable=missing-class-docstring, missing-function-docstring
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))

from apx.remotefile import (  # noqa: E402
    AcceptHeaderCmd,
    FileInfo,
    FileManager,
    Greeting,
    PublishFileCmd,
    decode_command,
    decode_data_message,
    decode_frame,
    encode_command_message,
)
from apx.transport import ReconnectConfig, TcpConnection, UnixConnection  # noqa: E402


def _recv_exact_frame(sock: socket.socket, timeout: float = 2.0) -> bytes:
    """Read bytes from ``sock`` until one complete NumHeader32 frame is decoded."""
    sock.settimeout(timeout)
    buf = bytearray()
    while True:
        consumed, payload = decode_frame(buf)
        if consumed > 0 and payload is not None:
            return payload
        chunk = sock.recv(4096)
        if not chunk:
            raise EOFError("peer closed socket before completing frame")
        buf.extend(chunk)


class TestReconnectConfig(unittest.TestCase):

    def test_validation(self):
        cfg = ReconnectConfig(enabled=True, interval=0.5, max_delay=4.0, max_attempts=3)
        self.assertTrue(cfg.enabled)
        self.assertEqual(cfg.interval, 0.5)
        self.assertEqual(cfg.max_delay, 4.0)
        self.assertEqual(cfg.max_attempts, 3)

        with self.assertRaises(ValueError):
            ReconnectConfig(interval=-1.0)
        with self.assertRaises(ValueError):
            ReconnectConfig(interval=2.0, max_delay=1.0)
        with self.assertRaises(ValueError):
            ReconnectConfig(max_attempts=-1)


class TestTcpConnection(unittest.TestCase):

    def test_tcp_handshake_partial_reads_and_clean_disconnect(self):
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(("127.0.0.1", 0))
        server_sock.listen(1)
        port = server_sock.getsockname()[1]

        connected_event = threading.Event()
        disconnected_event = threading.Event()
        accepted_ids: list[int] = []

        fm = FileManager(header_size=32)

        def on_connected(cid: int) -> None:
            accepted_ids.append(cid)
            connected_event.set()

        fm.on_connected = on_connected
        local_file = fm.create_local_file(FileInfo(name="TcpNode.out", size=4))

        def server_worker() -> None:
            peer, _ = server_sock.accept()
            try:
                greeting_raw = _recv_exact_frame(peer)
                self.assertEqual(Greeting.decode(greeting_raw), Greeting(message_size=32))

                # Send AcceptHeaderCmd 1 byte at a time to exercise partial reads
                accept_frame = encode_command_message(AcceptHeaderCmd(connection_id=99))
                for b in accept_frame:
                    peer.sendall(bytes([b]))
                    time.sleep(0.002)

                # Expect PublishFileCmd from client
                pub_raw = _recv_exact_frame(peer)
                _, body = decode_data_message(pub_raw)
                self.assertEqual(decode_command(body), PublishFileCmd(local_file.file_info))
            finally:
                peer.close()

        server_thread = threading.Thread(target=server_worker, daemon=True)
        server_thread.start()

        try:
            with TcpConnection("127.0.0.1", port, connect_timeout=2.0) as conn:
                fm.set_send_handler(conn.send)
                conn.set_connect_handler(fm.start_handshake)
                conn.set_receive_handler(fm.feed)
                conn.set_disconnect_handler(disconnected_event.set)
                conn.connect()

                self.assertTrue(connected_event.wait(timeout=2.0))
                self.assertEqual(accepted_ids, [99])

                # Server closes socket -> disconnect handler must fire promptly (no hang!)
                self.assertTrue(disconnected_event.wait(timeout=2.0))
                self.assertFalse(conn.is_connected)
                with self.assertRaises(ConnectionError):
                    conn.send(b"\x01")
        finally:
            server_thread.join(timeout=2.0)
            server_sock.close()

    def test_tcp_auto_reconnect_republishes_local_files(self):
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(("127.0.0.1", 0))
        server_sock.listen(2)
        port = server_sock.getsockname()[1]

        connected_ids: list[int] = []
        second_connect = threading.Event()
        second_publish_seen = threading.Event()
        disconnect_count = 0

        fm = FileManager(header_size=32)
        local_file = fm.create_local_file(FileInfo(name="ReconnNode.out", size=4))

        def on_fm_connected(cid: int) -> None:
            connected_ids.append(cid)
            if len(connected_ids) == 2:
                second_connect.set()

        fm.on_connected = on_fm_connected

        def on_transport_disconnect() -> None:
            nonlocal disconnect_count
            disconnect_count += 1
            fm.reset_session()

        server_seen_publishes: list[str] = []

        def server_worker() -> None:
            for session_id in (101, 102):
                peer, _ = server_sock.accept()
                try:
                    greeting_raw = _recv_exact_frame(peer)
                    self.assertEqual(Greeting.decode(greeting_raw), Greeting(message_size=32))
                    peer.sendall(encode_command_message(AcceptHeaderCmd(connection_id=session_id)))
                    pub_raw = _recv_exact_frame(peer)
                    _, body = decode_data_message(pub_raw)
                    cmd = decode_command(body)
                    assert isinstance(cmd, PublishFileCmd)
                    server_seen_publishes.append(cmd.file_info.name)
                    if session_id == 102:
                        second_publish_seen.set()
                finally:
                    # Drop session 101 immediately to trigger auto-reconnect; hold 102 briefly
                    if session_id == 102:
                        second_connect.wait(timeout=2.0)
                    peer.close()

        server_thread = threading.Thread(target=server_worker, daemon=True)
        server_thread.start()

        try:
            reconnect_cfg = ReconnectConfig(enabled=True, interval=0.05, max_delay=0.2)
            with TcpConnection("127.0.0.1", port, connect_timeout=2.0, reconnect=reconnect_cfg) as conn:
                fm.set_send_handler(conn.send)
                conn.set_connect_handler(fm.start_handshake)
                conn.set_receive_handler(fm.feed)
                conn.set_disconnect_handler(on_transport_disconnect)
                conn.connect()

                self.assertTrue(second_connect.wait(timeout=3.0))
                self.assertTrue(second_publish_seen.wait(timeout=3.0))
                self.assertEqual(connected_ids, [101, 102])
                self.assertGreaterEqual(disconnect_count, 1)
        finally:
            server_thread.join(timeout=2.0)
            server_sock.close()

        self.assertEqual(server_seen_publishes, [local_file.name, local_file.name])

    def test_close_aborts_reconnect_wait_immediately(self):
        server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_sock.bind(("127.0.0.1", 0))
        server_sock.listen(1)
        port = server_sock.getsockname()[1]

        disconnected = threading.Event()

        def drop_immediately() -> None:
            peer, _ = server_sock.accept()
            peer.close()
            server_sock.close()

        t = threading.Thread(target=drop_immediately, daemon=True)
        t.start()

        # Long 10s reconnect interval; close() must abort immediately without waiting 10s
        conn = TcpConnection(
            "127.0.0.1",
            port,
            connect_timeout=1.0,
            reconnect=ReconnectConfig(enabled=True, interval=10.0),
        )
        conn.set_disconnect_handler(disconnected.set)
        conn.connect()
        self.assertTrue(disconnected.wait(timeout=2.0))

        t0 = time.monotonic()
        conn.close()
        elapsed = time.monotonic() - t0
        t.join(timeout=2.0)
        self.assertLess(elapsed, 1.0)


@unittest.skipUnless(hasattr(socket, "AF_UNIX"), "UNIX domain sockets not supported on this platform")
class TestUnixConnection(unittest.TestCase):

    def test_unix_socket_handshake_and_disconnect(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            sock_path = os.path.join(tmpdir, "apx_test.sock")
            server_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            server_sock.bind(sock_path)
            server_sock.listen(1)

            connected_event = threading.Event()
            disconnected_event = threading.Event()
            fm = FileManager(header_size=32)
            fm.on_connected = lambda _cid: connected_event.set()

            def server_worker() -> None:
                peer, _ = server_sock.accept()
                try:
                    greeting_raw = _recv_exact_frame(peer)
                    self.assertEqual(Greeting.decode(greeting_raw), Greeting(message_size=32))
                    peer.sendall(encode_command_message(AcceptHeaderCmd(connection_id=55)))
                    time.sleep(0.05)
                finally:
                    peer.close()

            server_thread = threading.Thread(target=server_worker, daemon=True)
            server_thread.start()

            try:
                with UnixConnection(sock_path, connect_timeout=2.0) as conn:
                    fm.set_send_handler(conn.send)
                    conn.set_connect_handler(fm.start_handshake)
                    conn.set_receive_handler(fm.feed)
                    conn.set_disconnect_handler(disconnected_event.set)
                    conn.connect()

                    self.assertTrue(connected_event.wait(timeout=2.0))
                    self.assertEqual(fm.connection_id, 55)
                    self.assertTrue(disconnected_event.wait(timeout=2.0))
            finally:
                server_thread.join(timeout=2.0)
                server_sock.close()


if __name__ == "__main__":
    unittest.main()
