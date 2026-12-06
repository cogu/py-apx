"""Lightweight in-process RemoteFile v1.1 mock APX server for integration tests."""
from __future__ import annotations

import os
import selectors
import socket
import struct
import threading
from dataclasses import dataclass, field
from typing import Callable

from apx.remotefile import (
    CMD_AREA_START_ADDRESS,
    PORT_COUNT_ADDRESS_START,
    AcceptHeaderCmd,
    CloseFileCmd,
    FileInfo,
    FileMap,
    Greeting,
    OpenFileCmd,
    PublishFileCmd,
    RevokeFileCmd,
    decode_command,
    decode_data_message,
    decode_frame,
    encode_command_message,
    encode_message,
)
from apx.runtime import NodeInstance, PortInstance


@dataclass
class _MockNodeState:
    """Server-side mirror state for one client node."""

    node_instance: NodeInstance
    out_data: bytearray
    in_data: bytearray
    cout_data: bytearray
    cin_data: bytearray
    cout_addr: int | None = None
    cin_addr: int | None = None
    in_addr: int | None = None
    cout_open: bool = False
    cin_open: bool = False
    in_open: bool = False
    files_published: bool = False


@dataclass
class _MockPeer:
    """Server-side state for one connected TCP/UNIX client socket."""

    conn_id: int
    sock: socket.socket
    rx_buf: bytearray = field(default_factory=bytearray)
    greeting_done: bool = False
    client_files: FileMap = field(default_factory=lambda: FileMap(is_remote=True))
    apx_buffers: dict[str, bytearray] = field(default_factory=dict)
    pending_out_files: dict[str, int] = field(default_factory=dict)
    nodes: dict[str, _MockNodeState] = field(default_factory=dict)
    node_by_out_addr: dict[int, _MockNodeState] = field(default_factory=dict)
    next_in_addr: int = 0x00000000
    next_count_addr: int = PORT_COUNT_ADDRESS_START


class MockApxServer:
    """Minimal in-process RemoteFile v1.1 APX server supporting TCP and UNIX listeners."""

    def __init__(self, tcp_port: int | None = None, unix_path: str | None = None) -> None:
        self._tcp_port = tcp_port
        self._unix_path = unix_path
        self._tcp_sock: socket.socket | None = None
        self._unix_sock: socket.socket | None = None
        self._wake_rx: socket.socket | None = None
        self._wake_tx: socket.socket | None = None
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._peers: dict[int, _MockPeer] = {}
        self._next_conn_id = 1
        self._lock = threading.RLock()

    @property
    def tcp_port(self) -> int | None:
        """Return bound TCP port if TCP listener is active."""
        return self._tcp_port

    @property
    def unix_path(self) -> str | None:
        """Return bound UNIX socket path if UNIX listener is active."""
        return self._unix_path

    def start(self) -> None:
        """Bind listening sockets and start the background server loop."""
        self._stop_event.clear()
        wake_rx, wake_tx = socket.socketpair()
        wake_rx.setblocking(False)
        wake_tx.setblocking(False)
        self._wake_rx = wake_rx
        self._wake_tx = wake_tx

        if self._tcp_port is not None:
            tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            tcp_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            tcp_sock.bind(("127.0.0.1", self._tcp_port))
            tcp_sock.listen(16)
            tcp_sock.setblocking(False)
            self._tcp_port = tcp_sock.getsockname()[1]
            self._tcp_sock = tcp_sock

        if self._unix_path is not None and hasattr(socket, "AF_UNIX"):
            if os.path.exists(self._unix_path):
                os.unlink(self._unix_path)
            unix_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            unix_sock.bind(self._unix_path)
            unix_sock.listen(16)
            unix_sock.setblocking(False)
            self._unix_sock = unix_sock

        self._thread = threading.Thread(target=self._run_loop, name="mock-apx-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the server loop and close all client and listening sockets."""
        self._stop_event.set()
        if self._wake_tx is not None:
            try:
                self._wake_tx.send(b"\x01")
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        for sock in (self._tcp_sock, self._unix_sock, self._wake_rx, self._wake_tx):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self._tcp_sock = None
        self._unix_sock = None
        self._wake_rx = None
        self._wake_tx = None
        if self._unix_path is not None and os.path.exists(self._unix_path):
            try:
                os.unlink(self._unix_path)
            except OSError:
                pass

    def _run_loop(self) -> None:
        assert self._wake_rx is not None
        with selectors.DefaultSelector() as sel:
            sel.register(self._wake_rx, selectors.EVENT_READ, data=("wake", None))
            if self._tcp_sock is not None:
                sel.register(self._tcp_sock, selectors.EVENT_READ, data=("accept", self._tcp_sock))
            if self._unix_sock is not None:
                sel.register(self._unix_sock, selectors.EVENT_READ, data=("accept", self._unix_sock))

            while not self._stop_event.is_set():
                for key, _mask in sel.select():
                    if self._stop_event.is_set():
                        break
                    kind, obj = key.data
                    if kind == "wake":
                        self._drain_wake()
                    elif kind == "accept":
                        self._accept_peer(sel, obj)
                    elif kind == "peer":
                        self._read_peer(sel, obj)

            for peer in list(self._peers.values()):
                try:
                    sel.unregister(peer.sock)
                except (KeyError, ValueError):
                    pass
                peer.sock.close()
            self._peers.clear()

    def _drain_wake(self) -> None:
        assert self._wake_rx is not None
        try:
            self._wake_rx.recv(1024)
        except OSError:
            pass

    def _accept_peer(self, sel: selectors.BaseSelector, listen_sock: socket.socket) -> None:
        try:
            client_sock, _ = listen_sock.accept()
        except OSError:
            return
        client_sock.setblocking(False)
        peer = _MockPeer(conn_id=self._next_conn_id, sock=client_sock)
        self._next_conn_id += 1
        self._peers[peer.conn_id] = peer
        sel.register(client_sock, selectors.EVENT_READ, data=("peer", peer))

    def _read_peer(self, sel: selectors.BaseSelector, peer: _MockPeer) -> None:
        try:
            chunk = peer.sock.recv(4096)
        except BlockingIOError:
            return
        except OSError:
            chunk = b""

        if not chunk:
            self._disconnect_peer(sel, peer)
            return

        peer.rx_buf.extend(chunk)
        offset = 0
        end = len(peer.rx_buf)
        while offset < end:
            consumed, payload = decode_frame(peer.rx_buf, offset=offset, end=end, header_size=32)
            if consumed == 0 or payload is None:
                break
            offset += consumed
            self._handle_frame(peer, payload)
        if offset > 0:
            del peer.rx_buf[:offset]

    def _disconnect_peer(self, sel: selectors.BaseSelector, peer: _MockPeer) -> None:
        try:
            sel.unregister(peer.sock)
        except (KeyError, ValueError):
            pass
        try:
            peer.sock.close()
        except OSError:
            pass
        self._peers.pop(peer.conn_id, None)
        if peer.nodes:
            self._recompute_routing_and_notify()

    def _send_frame(self, peer: _MockPeer, frame: bytes) -> None:
        try:
            peer.sock.sendall(frame)
        except OSError:
            pass

    def _handle_frame(self, peer: _MockPeer, payload: bytes) -> None:
        if not peer.greeting_done:
            Greeting.decode(payload)
            peer.greeting_done = True
            self._send_frame(peer, encode_command_message(AcceptHeaderCmd(connection_id=peer.conn_id)))
            return

        addr_header, body = decode_data_message(payload)
        if addr_header.address == CMD_AREA_START_ADDRESS:
            self._handle_command(peer, decode_command(body))
        else:
            self._handle_client_write(peer, addr_header.address, body)

    def _handle_command(self, peer: _MockPeer, cmd: object) -> None:
        if isinstance(cmd, PublishFileCmd):
            f = peer.client_files.add(cmd.file_info)
            if f.name.endswith(".apx"):
                peer.apx_buffers[f.name] = bytearray(f.size)
                self._send_frame(peer, encode_command_message(OpenFileCmd(address=f.address)))
            elif f.name.endswith(".out"):
                node_name = f.name[:-4]
                peer.pending_out_files[node_name] = f.address
                if node_name in peer.nodes:
                    self._bind_and_open_out(peer, peer.nodes[node_name], f.address)
        elif isinstance(cmd, OpenFileCmd):
            self._handle_client_open(peer, cmd.address)
        elif isinstance(cmd, CloseFileCmd):
            self._handle_client_close(peer, cmd.address)
        elif isinstance(cmd, RevokeFileCmd):
            peer.client_files.remove(cmd.address)

    def _bind_and_open_out(self, peer: _MockPeer, state: _MockNodeState, out_addr: int) -> None:
        peer.node_by_out_addr[out_addr] = state
        self._send_frame(peer, encode_command_message(OpenFileCmd(address=out_addr)))

    def _handle_client_write(self, peer: _MockPeer, address: int, body: bytes) -> None:
        f = peer.client_files.find_by_address(address)
        if f is None:
            return
        offset = address - f.address

        if f.name.endswith(".apx"):
            buf = peer.apx_buffers[f.name]
            buf[offset:offset + len(body)] = body
            if offset + len(body) >= f.size:
                self._ingest_node_definition(peer, bytes(buf).decode("utf-8"))
        elif f.name.endswith(".out"):
            state = peer.node_by_out_addr.get(f.address)
            if state is None:
                return
            state.out_data[offset:offset + len(body)] = body
            if not state.files_published:
                self._recompute_routing_and_notify()
                self._publish_server_files_for_node(peer, state)
            else:
                self._route_provide_delta(peer, state, offset, len(body))

    def _ingest_node_definition(self, peer: _MockPeer, apx_text: str) -> None:
        from apx.parser import NodeParser  # pylint: disable=import-outside-toplevel

        model_node = NodeParser().loads(apx_text)
        ni = NodeInstance(model_node)
        state = _MockNodeState(
            node_instance=ni,
            out_data=bytearray(ni.node_data.read_out_snapshot()),
            in_data=bytearray(ni.node_data.read_in_snapshot()),
            cout_data=bytearray(ni.node_data.cout_size),
            cin_data=bytearray(ni.node_data.cin_size),
        )
        peer.nodes[ni.name] = state

        if ni.node_data.out_size == 0:
            self._recompute_routing_and_notify()
            self._publish_server_files_for_node(peer, state)
        elif ni.name in peer.pending_out_files:
            self._bind_and_open_out(peer, state, peer.pending_out_files[ni.name])

    def _publish_server_files_for_node(self, peer: _MockPeer, state: _MockNodeState) -> None:
        state.files_published = True
        ni = state.node_instance

        if len(state.cout_data) > 0:
            state.cout_addr = peer.next_count_addr
            peer.next_count_addr += 0x400
            info = FileInfo(name=f"{ni.name}.cout", size=len(state.cout_data), address=state.cout_addr)
            self._send_frame(peer, encode_command_message(PublishFileCmd(info)))

        if len(state.cin_data) > 0:
            state.cin_addr = peer.next_count_addr
            peer.next_count_addr += 0x400
            info = FileInfo(name=f"{ni.name}.cin", size=len(state.cin_data), address=state.cin_addr)
            self._send_frame(peer, encode_command_message(PublishFileCmd(info)))

        if len(state.in_data) > 0:
            state.in_addr = peer.next_in_addr
            peer.next_in_addr += 0x400
            info = FileInfo(name=f"{ni.name}.in", size=len(state.in_data), address=state.in_addr)
            self._send_frame(peer, encode_command_message(PublishFileCmd(info)))

    def _handle_client_open(self, peer: _MockPeer, address: int) -> None:
        for state in peer.nodes.values():
            if state.cout_addr == address:
                state.cout_open = True
                self._send_frame(peer, encode_message(address, state.cout_data))
                return
            if state.cin_addr == address:
                state.cin_open = True
                self._send_frame(peer, encode_message(address, state.cin_data))
                return
            if state.in_addr == address:
                state.in_open = True
                self._send_frame(peer, encode_message(address, state.in_data))
                return

    def _handle_client_close(self, peer: _MockPeer, address: int) -> None:
        for state in peer.nodes.values():
            if state.cout_addr == address:
                state.cout_open = False
                return
            if state.cin_addr == address:
                state.cin_open = False
                return
            if state.in_addr == address:
                state.in_open = False
                return

    def _iter_all_nodes(self) -> list[tuple[_MockPeer, _MockNodeState]]:
        result: list[tuple[_MockPeer, _MockNodeState]] = []
        for peer in self._peers.values():
            for state in peer.nodes.values():
                result.append((peer, state))
        return result

    def _recompute_counts_and_initial_in(self) -> None:
        """Recalculate `.cin`, `.cout`, and matched `.in` snapshots in memory without sending."""
        all_nodes = self._iter_all_nodes()
        providers: dict[str, tuple[_MockNodeState, PortInstance]] = {}
        for _peer, state in all_nodes:
            for p_port in state.node_instance.provide_ports:
                providers.setdefault(p_port.name, (state, p_port))

        consumer_counts: dict[str, int] = {}
        for _peer, state in all_nodes:
            for r_port in state.node_instance.require_ports:
                prov_entry = providers.get(r_port.name)
                if prov_entry is not None and prov_entry[1].data_size == r_port.data_size:
                    prov_state, prov_port = prov_entry
                    consumer_counts[r_port.name] = consumer_counts.get(r_port.name, 0) + 1
                    struct.pack_into("<H", state.cin_data, r_port.count_offset, 1)
                    raw = prov_state.out_data[prov_port.data_offset:prov_port.data_offset + prov_port.data_size]
                    state.in_data[r_port.data_offset:r_port.data_offset + r_port.data_size] = raw
                else:
                    struct.pack_into("<H", state.cin_data, r_port.count_offset, 0)

        for _peer, state in all_nodes:
            for p_port in state.node_instance.provide_ports:
                cnt = consumer_counts.get(p_port.name, 0)
                struct.pack_into("<H", state.cout_data, p_port.count_offset, cnt)

    def _recompute_routing_and_notify(self) -> None:
        """Recompute routing across all peers and flush changes in `.cin`, `.cout`, `.in` order."""
        all_nodes = self._iter_all_nodes()
        old_states = {
            id(state): (bytes(state.cin_data), bytes(state.cout_data), bytes(state.in_data))
            for _peer, state in all_nodes
        }
        self._recompute_counts_and_initial_in()

        for peer, state in all_nodes:
            old_cin, old_cout, old_in = old_states[id(state)]
            if state.cin_open and state.cin_addr is not None and bytes(state.cin_data) != old_cin:
                self._send_frame(peer, encode_message(state.cin_addr, state.cin_data))
            if state.cout_open and state.cout_addr is not None and bytes(state.cout_data) != old_cout:
                self._send_frame(peer, encode_message(state.cout_addr, state.cout_data))
            if state.in_open and state.in_addr is not None and bytes(state.in_data) != old_in:
                self._send_frame(peer, encode_message(state.in_addr, state.in_data))

    def _route_provide_delta(self, _src_peer: _MockPeer, src_state: _MockNodeState, offset: int, size: int) -> None:
        """Forward changed provide port bytes to all matching open require ports."""
        affected_ids = src_state.node_instance.provide_byte_map.lookup_range(offset, size)
        all_nodes = self._iter_all_nodes()
        for pid in affected_ids:
            p_port = src_state.node_instance.provide_ports[pid]
            raw = bytes(src_state.out_data[p_port.data_offset:p_port.data_offset + p_port.data_size])
            for dst_peer, dst_state in all_nodes:
                r_port = dst_state.node_instance.find_require_port(p_port.name)
                if r_port is not None and r_port.data_size == p_port.data_size:
                    dst_state.in_data[r_port.data_offset:r_port.data_offset + r_port.data_size] = raw
                    if dst_state.in_open and dst_state.in_addr is not None:
                        self._send_frame(dst_peer, encode_message(dst_state.in_addr + r_port.data_offset, raw))


def reserve_free_tcp_port() -> int:
    """Find an unused localhost TCP port within IANA user range (1024..49151) accepted by apx-server."""
    import random  # pylint: disable=import-outside-toplevel

    for _ in range(100):
        candidate = random.randint(15000, 49000)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError("could not find an available TCP port in 15000..49000")


def wait_until(predicate: Callable[[], bool], timeout: float = 3.0, interval: float = 0.01) -> bool:
    """Poll ``predicate`` until it returns True or ``timeout`` expires."""
    import time  # pylint: disable=import-outside-toplevel

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()
