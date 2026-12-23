"""Threaded TCP and UNIX domain socket connections with optional auto-reconnect."""
from __future__ import annotations

from abc import abstractmethod
from collections import deque
from dataclasses import dataclass
import selectors
import socket
import threading
from typing import Any, Callable

from apx.transport.base import Connection

DEFAULT_RECV_SIZE = 4096
DEFAULT_CONNECT_TIMEOUT = 5.0


@dataclass(frozen=True)
class ReconnectConfig:
    """Configuration for automatic reconnect on unexpected socket disconnect.

    When passed to :class:`TcpConnection`, :class:`UnixConnection`,
    :meth:`apx.client.Client.connect_tcp`, or
    :meth:`apx.client.Client.connect_unix`, the background I/O thread retries
    connecting whenever the server drops the socket unexpectedly (explicit
    :meth:`SocketConnection.close` stops the reconnect loop immediately).

    Attributes:
        enabled: Whether automatic reconnection is active. Defaults to
            ``False``.
        interval: Initial wait time in seconds before each reconnect attempt.
            Defaults to ``1.0``.
        max_delay: Optional upper bound in seconds for exponential backoff.
            When ``None`` (the default), ``interval`` stays constant. When set,
            the delay doubles after each failed attempt up to ``max_delay``.
        max_attempts: Optional maximum number of reconnect attempts before
            giving up. ``None`` (the default) retries indefinitely.

    Raises:
        ValueError: If ``interval`` or ``max_attempts`` is negative, or if
            ``max_delay`` is smaller than ``interval``.
    """

    enabled: bool = False
    interval: float = 1.0
    max_delay: float | None = None
    max_attempts: int | None = None

    def __post_init__(self) -> None:
        if self.interval < 0:
            raise ValueError("reconnect interval must be non-negative")
        if self.max_delay is not None and self.max_delay < self.interval:
            raise ValueError("max_delay must be greater than or equal to interval")
        if self.max_attempts is not None and self.max_attempts < 0:
            raise ValueError("max_attempts must be non-negative")


class SocketConnection(Connection):
    """Base threaded non-blocking socket connection using a single selector I/O thread.

    Manages non-blocking socket reads and writes in one daemon thread driven by
    :mod:`selectors`, with an internal ``socketpair`` wakeup channel so queued
    writes and :meth:`close` wake the selector immediately. Supports the
    context-manager protocol (``with conn:``).

    Subclasses implement ``_create_connected_socket()`` for a specific
    address family (see :class:`TcpConnection` and :class:`UnixConnection`).

    Args:
        connect_timeout: Timeout in seconds for each socket connect attempt.
            Defaults to ``DEFAULT_CONNECT_TIMEOUT`` (5.0 s).
        reconnect: Optional :class:`ReconnectConfig`. Defaults to auto-reconnect
            disabled.
        recv_size: Maximum bytes read per ``recv()`` call. Defaults to
            ``DEFAULT_RECV_SIZE`` (4096).

    Raises:
        ValueError: If ``connect_timeout`` or ``recv_size`` is not positive.
    """

    def __init__(
        self,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        reconnect: ReconnectConfig | None = None,
        recv_size: int = DEFAULT_RECV_SIZE,
    ) -> None:
        if connect_timeout <= 0:
            raise ValueError("connect_timeout must be positive")
        if recv_size <= 0:
            raise ValueError("recv_size must be positive")

        self._connect_timeout = connect_timeout
        self._reconnect = reconnect if reconnect is not None else ReconnectConfig()
        self._recv_size = recv_size

        self._lock = threading.Lock()
        self._connected = False
        self._tx_chunks: deque[bytes] = deque()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._sock: socket.socket | None = None
        self._wake_rx: socket.socket | None = None
        self._wake_tx: socket.socket | None = None

        self._connect_handler: Callable[[], None] | None = None
        self._receive_handler: Callable[[bytes], Any] | None = None
        self._disconnect_handler: Callable[[], None] | None = None

    @property
    def is_connected(self) -> bool:
        """Return True if the socket is currently connected."""
        with self._lock:
            return self._connected

    @property
    def reconnect_config(self) -> ReconnectConfig:
        """Return the active ReconnectConfig."""
        return self._reconnect

    def set_connect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register callback invoked on initial connect and each successful reconnect.

        Args:
            handler: Zero-argument callback, or ``None`` to clear.
        """
        with self._lock:
            self._connect_handler = handler

    def set_receive_handler(self, handler: Callable[[bytes], Any] | None) -> None:
        """Register callback invoked whenever raw bytes arrive from the socket.

        Args:
            handler: Callback accepting incoming ``bytes``, or ``None`` to clear.
        """
        with self._lock:
            self._receive_handler = handler

    def set_disconnect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register callback invoked whenever the socket disconnects unexpectedly.

        Args:
            handler: Zero-argument callback, or ``None`` to clear.
        """
        with self._lock:
            self._disconnect_handler = handler

    @abstractmethod
    def _create_connected_socket(self) -> socket.socket:
        """Create, configure, and connect a new OS socket."""

    def _open_wakeup_pair(self) -> None:
        """Create a non-blocking socketpair used to wake the selector thread immediately."""
        wake_rx, wake_tx = socket.socketpair()
        wake_rx.setblocking(False)
        wake_tx.setblocking(False)
        self._wake_rx = wake_rx
        self._wake_tx = wake_tx

    def _close_wakeup_pair(self) -> None:
        """Close the wakeup socketpair if open."""
        for sock in (self._wake_rx, self._wake_tx):
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
        self._wake_rx = None
        self._wake_tx = None

    def _signal_wakeup(self) -> None:
        """Wake up the selector I/O loop if running."""
        wake_tx = self._wake_tx
        if wake_tx is not None:
            try:
                wake_tx.send(b"\x01")
            except OSError:
                pass

    def _drain_wakeup(self) -> None:
        """Drain pending wakeup bytes from the wakeup socket."""
        wake_rx = self._wake_rx
        if wake_rx is None:
            return
        while True:
            try:
                chunk = wake_rx.recv(1024)
                if not chunk:
                    break
            except BlockingIOError:
                break
            except OSError:
                break

    def connect(self) -> None:
        """Connect to the remote endpoint and start the background I/O thread.

        Raises:
            RuntimeError: If this connection's I/O thread is already running.
            OSError: If opening or connecting the socket fails.
        """
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("SocketConnection is already running")

        self._stop_event.clear()
        sock = self._create_connected_socket()
        sock.setblocking(False)
        self._open_wakeup_pair()

        with self._lock:
            self._sock = sock
            self._connected = True
            self._tx_chunks.clear()
            connect_handler = self._connect_handler

        if connect_handler is not None:
            connect_handler()

        self._thread = threading.Thread(
            target=self._io_loop,
            name=f"apx-io-{type(self).__name__}",
            daemon=True,
        )
        self._thread.start()

    def send(self, data: bytes) -> None:
        """Queue raw wire bytes for transmission on the background I/O thread.

        Safe to call from any thread; wakes the selector thread immediately so
        ``data`` is flushed without polling delay.

        Args:
            data: Raw wire bytes to transmit. Empty payloads are ignored.

        Raises:
            ConnectionError: If the socket is not currently connected.
        """
        if not data:
            return
        with self._lock:
            if not self._connected:
                raise ConnectionError("cannot send on a disconnected SocketConnection")
            self._tx_chunks.append(bytes(data))
        self._signal_wakeup()

    def close(self) -> None:
        """Stop the I/O thread, abort any reconnect loop, and close all sockets cleanly.

        Safe to call multiple times or from inside a callback. Does not invoke
        the disconnect handler.
        """
        self._stop_event.set()
        self._signal_wakeup()

        thread = self._thread
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=5.0)

        self._close_active_socket(notify_disconnect=False)
        self._close_wakeup_pair()
        self._thread = None

    def _close_active_socket(self, notify_disconnect: bool) -> None:
        """Close the active socket, clear queued TX bytes, and optionally notify disconnect."""
        with self._lock:
            sock = self._sock
            self._sock = None
            was_connected = self._connected
            self._connected = False
            self._tx_chunks.clear()
            disconnect_handler = self._disconnect_handler

        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

        if notify_disconnect and was_connected and disconnect_handler is not None:
            disconnect_handler()

    def _has_pending_tx(self) -> bool:
        """Return True if outgoing chunks are queued for transmission."""
        with self._lock:
            return bool(self._tx_chunks)

    def _flush_tx(self, sock: socket.socket) -> bool:
        """Attempt to send queued outgoing bytes on non-blocking ``sock``.

        Returns:
            ``False`` if a fatal socket error occurred, ``True`` otherwise.
        """
        while True:
            with self._lock:
                if not self._tx_chunks:
                    return True
                chunk = self._tx_chunks[0]
            try:
                sent = sock.send(chunk)
            except BlockingIOError:
                return True
            except OSError:
                return False

            if sent == 0:
                return False

            with self._lock:
                if not self._tx_chunks:
                    return True
                if sent >= len(chunk):
                    self._tx_chunks.popleft()
                else:
                    self._tx_chunks[0] = chunk[sent:]

    def _read_rx(self, sock: socket.socket) -> bool:
        """Read available bytes from non-blocking ``sock`` and dispatch to receive handler.

        Returns:
            ``False`` if EOF or a socket error occurred, ``True`` otherwise.
        """
        try:
            data = sock.recv(self._recv_size)
        except BlockingIOError:
            return True
        except OSError:
            return False

        if not data:
            return False

        with self._lock:
            receive_handler = self._receive_handler
        if receive_handler is not None:
            receive_handler(data)
        return True

    def _serve_active_socket(self, sock: socket.socket) -> None:
        """Run the selector read/write loop until ``sock`` disconnects or stop is requested."""
        wake_rx = self._wake_rx
        if wake_rx is None:
            return

        with selectors.DefaultSelector() as selector:
            selector.register(wake_rx, selectors.EVENT_READ, data="wake")
            current_events = selectors.EVENT_READ | (
                selectors.EVENT_WRITE if self._has_pending_tx() else 0
            )
            selector.register(sock, current_events, data="sock")

            while not self._stop_event.is_set():
                desired_events = selectors.EVENT_READ | (
                    selectors.EVENT_WRITE if self._has_pending_tx() else 0
                )
                if desired_events != current_events:
                    selector.modify(sock, desired_events, data="sock")
                    current_events = desired_events

                ready = selector.select()
                if self._stop_event.is_set():
                    break

                alive = True
                for key, mask in ready:
                    if key.data == "wake":
                        self._drain_wakeup()
                    elif key.data == "sock":
                        if mask & selectors.EVENT_READ:
                            if not self._read_rx(sock):
                                alive = False
                                break
                        if mask & selectors.EVENT_WRITE:
                            if not self._flush_tx(sock):
                                alive = False
                                break
                if not alive:
                    break

    def _attempt_reconnect(self) -> socket.socket | None:
        """Retry connecting according to ``ReconnectConfig`` until connected, stopped, or exhausted."""
        attempt = 0
        delay = self._reconnect.interval

        while not self._stop_event.is_set():
            if self._reconnect.max_attempts is not None and attempt >= self._reconnect.max_attempts:
                return None

            if delay > 0 and self._stop_event.wait(delay):
                return None

            attempt += 1
            try:
                new_sock = self._create_connected_socket()
                new_sock.setblocking(False)
                return new_sock
            except OSError:
                if self._reconnect.max_delay is not None:
                    delay = min(delay * 2.0, self._reconnect.max_delay) if delay > 0 else self._reconnect.max_delay
        return None

    def _io_loop(self) -> None:
        """Main background I/O and optional auto-reconnect supervisor loop."""
        while not self._stop_event.is_set():
            with self._lock:
                sock = self._sock
            if sock is None:
                break

            self._serve_active_socket(sock)
            was_stopped = self._stop_event.is_set()
            self._close_active_socket(notify_disconnect=not was_stopped)

            if was_stopped or not self._reconnect.enabled:
                break

            new_sock = self._attempt_reconnect()
            if new_sock is None or self._stop_event.is_set():
                if new_sock is not None:
                    try:
                        new_sock.close()
                    except OSError:
                        pass
                break

            with self._lock:
                self._sock = new_sock
                self._connected = True
                self._tx_chunks.clear()
                connect_handler = self._connect_handler

            if connect_handler is not None:
                connect_handler()

    def __enter__(self) -> SocketConnection:
        return self

    def __exit__(self, _exc_type: object, _exc_value: object, _traceback: object) -> None:
        self.close()


class TcpConnection(SocketConnection):
    """Threaded TCP/IP client connection.

    Args:
        host: Target hostname or IP address.
        port: Target TCP port number.
        tcp_nodelay: Enable ``TCP_NODELAY`` on the socket for lower latency.
            Defaults to ``True``.
        connect_timeout: Socket connect timeout in seconds. Defaults to
            ``DEFAULT_CONNECT_TIMEOUT`` (5.0 s).
        reconnect: Optional :class:`ReconnectConfig` for automatic reconnect.
    """

    def __init__(
        self,
        host: str,
        port: int,
        tcp_nodelay: bool = True,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        reconnect: ReconnectConfig | None = None,
    ) -> None:
        super().__init__(connect_timeout=connect_timeout, reconnect=reconnect)
        self._host = host
        self._port = port
        self._tcp_nodelay = tcp_nodelay

    @property
    def host(self) -> str:
        """Return target hostname or IP address."""
        return self._host

    @property
    def port(self) -> int:
        """Return target TCP port."""
        return self._port

    def _create_connected_socket(self) -> socket.socket:
        sock = socket.create_connection((self._host, self._port), timeout=self._connect_timeout)
        if self._tcp_nodelay:
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass
        return sock


class UnixConnection(SocketConnection):
    """Threaded UNIX domain socket client connection (POSIX platforms).

    Args:
        socket_path: Filesystem path to the target UNIX domain socket.
        connect_timeout: Socket connect timeout in seconds. Defaults to
            ``DEFAULT_CONNECT_TIMEOUT`` (5.0 s).
        reconnect: Optional :class:`ReconnectConfig` for automatic reconnect.

    Raises:
        NotImplementedError: On platforms where ``socket.AF_UNIX`` is
            unavailable.
    """

    def __init__(
        self,
        socket_path: str,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        reconnect: ReconnectConfig | None = None,
    ) -> None:
        if not hasattr(socket, "AF_UNIX"):
            raise NotImplementedError("UNIX domain sockets are not supported on this platform")
        super().__init__(connect_timeout=connect_timeout, reconnect=reconnect)
        self._socket_path = socket_path

    @property
    def socket_path(self) -> str:
        """Return target UNIX domain socket filesystem path."""
        return self._socket_path

    def _create_connected_socket(self) -> socket.socket:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(self._connect_timeout)
        try:
            sock.connect(self._socket_path)
        except Exception:
            sock.close()
            raise
        return sock
