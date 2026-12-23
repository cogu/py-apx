"""High-level APX Client API with O(1) port-ID callback dispatch."""
from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable, Mapping, overload

import apx.base as apx_base
import apx.model as apx_model
from apx.remotefile.file_manager import FileManager
from apx.runtime.node_instance import NodeInstance, PortInstance
from apx.runtime.node_manager import NodeManager
from apx.transport.base import Connection
from apx.transport.socket import (
    DEFAULT_CONNECT_TIMEOUT,
    ReconnectConfig,
    SocketConnection,
    TcpConnection,
    UnixConnection,
)


@dataclass
class _NodeCallbackTable:
    """Port-ID indexed callback tables for a single NodeInstance."""

    require_data: list[Callable[[Any], None] | None] = field(default_factory=list)
    require_count: list[Callable[[int], None] | None] = field(default_factory=list)
    provide_count: list[Callable[[int], None] | None] = field(default_factory=list)

    @classmethod
    def for_node(cls, node_instance: NodeInstance) -> _NodeCallbackTable:
        """Allocate empty O(1) callback tables sized to ``node_instance``."""
        return cls(
            require_data=[None] * len(node_instance.require_ports),
            require_count=[None] * len(node_instance.require_ports),
            provide_count=[None] * len(node_instance.provide_ports),
        )


@dataclass
class _ClientState:
    """Internal synchronization and callback registry for Client."""

    cond: threading.Condition = field(default_factory=threading.Condition)
    connection: Connection | None = None
    auto_reconnect: bool = False
    tables: dict[int, _NodeCallbackTable] = field(default_factory=dict)
    on_data_cb: Callable[[PortInstance, Any], None] | None = None
    on_port_count_cb: Callable[[PortInstance, int], None] | None = None
    on_connected_cb: Callable[[], None] | None = None
    on_disconnected_cb: Callable[[], None] | None = None
    on_error_cb: Callable[[int, str], None] | None = None


def _build_reconnect_config(
    reconnect: bool | ReconnectConfig,
    interval: float,
    max_delay: float | None,
    max_attempts: int | None,
) -> ReconnectConfig:
    """Normalize reconnect arguments into a ReconnectConfig instance."""
    if isinstance(reconnect, ReconnectConfig):
        return reconnect
    return ReconnectConfig(
        enabled=bool(reconnect),
        interval=interval,
        max_delay=max_delay,
        max_attempts=max_attempts,
    )


class Client:  # pylint: disable=too-many-public-methods
    """High-level APX v1.3 / RemoteFile v1.1 client with threaded transport support.

    ``Client`` binds one or more APX nodes to a network or in-memory transport,
    handles the RemoteFile v1.1 handshake and virtual file publishing, packs and
    unpacks port values via the APX VM, and dispatches incoming updates in O(1)
    time using integer port IDs.

    ``Client`` supports the context-manager protocol (``with apx.Client(...) as
    client:``), automatically disconnecting when the block exits.

    Args:
        node: Optional APX node to attach immediately. Accepts an APX/1.3 IDL
            text string, a builder :class:`~apx.base.Node`, a parsed
            :class:`~apx.model.Node`, or an existing
            :class:`~apx.runtime.node_instance.NodeInstance`.
        header_size: Wire-frame NumHeader bit width (``16`` or ``32``).
            Defaults to ``32``.
        auto_upgrade: When ``node`` is an APX/1.2 IDL string and this flag is
            ``True``, automatically upgrade it to APX/1.3 syntax before
            attaching. Defaults to ``False``.

    Example:
        .. code-block:: python

            import apx

            node = apx.Node("Dashboard")
            node.append(apx.RequirePort("VehicleSpeed", "S", "=0"))
            node.append(apx.ProvidePort("WarningLamp", "C", "=0"))

            with apx.Client(node) as client:
                client.on_port("VehicleSpeed", lambda v: print(f"Speed: {v}"))
                client.connect_tcp("127.0.0.1", 5000)
                if client.wait_connected(timeout=5.0):
                    client.write("WarningLamp", 1)
    """

    def __init__(
        self,
        node: apx_model.Node | apx_base.Node | NodeInstance | str | None = None,
        *,
        header_size: int = 32,
        auto_upgrade: bool = False,
    ) -> None:
        self._file_manager = FileManager(header_size=header_size)
        self._node_manager = NodeManager(self._file_manager)
        self._state = _ClientState()

        self._file_manager.on_connected = self._handle_handshake_connected
        self._file_manager.on_nack = self._handle_nack
        self._node_manager.on_require_port_data = self._handle_require_port_data
        self._node_manager.on_port_count_changed = self._handle_port_count_changed

        if isinstance(node, str):
            self.create_node(node, auto_upgrade=auto_upgrade)
        elif node is not None:
            self.attach_node(node)

    @property
    def is_connected(self) -> bool:
        """Return True if transport is connected and RMFP/1.1 handshake is complete."""
        conn = self._state.connection
        return conn is not None and conn.is_connected and self._file_manager.is_connected

    @property
    def connection_id(self) -> int | None:
        """Return the server-assigned 32-bit connection ID, or None if not connected."""
        return self._file_manager.connection_id

    @property
    def node(self) -> NodeInstance | None:
        """Return the primary (most recently attached) NodeInstance, or None."""
        return self._node_manager.last_attached_node

    @property
    def node_manager(self) -> NodeManager:
        """Return the underlying NodeManager."""
        return self._node_manager

    @property
    def file_manager(self) -> FileManager:
        """Return the underlying decoupled FileManager."""
        return self._file_manager

    def attach_node(self, node: apx_model.Node | apx_base.Node | NodeInstance) -> NodeInstance:
        """Attach an APX node to this client and allocate O(1) port-ID callback tables.

        Args:
            node: A builder :class:`~apx.base.Node`, a parsed :class:`~apx.model.Node`,
                or an existing :class:`~apx.runtime.node_instance.NodeInstance`.

        Returns:
            The attached :class:`~apx.runtime.node_instance.NodeInstance`.
        """
        node_instance = self._node_manager.attach_node(node)
        with self._state.cond:
            self._state.tables[id(node_instance)] = _NodeCallbackTable.for_node(node_instance)
        return node_instance

    def create_node(self, apx_text: str, *, auto_upgrade: bool = False) -> NodeInstance:
        """Parse an APX/1.3 IDL text definition and attach the resulting node.

        Args:
            apx_text: APX IDL definition text (for example loaded from an
                ``.apx`` file).
            auto_upgrade: If ``True``, automatically upgrade APX/1.2 input to
                APX/1.3 before compiling and attaching. Defaults to ``False``.

        Returns:
            The newly created and attached :class:`~apx.runtime.node_instance.NodeInstance`.

        Raises:
            apx.exception.ParseError: If ``apx_text`` cannot be parsed (or is
                APX/1.2 when ``auto_upgrade`` is ``False``).
        """
        node_instance = self._node_manager.build_node(apx_text, auto_upgrade=auto_upgrade)
        with self._state.cond:
            self._state.tables[id(node_instance)] = _NodeCallbackTable.for_node(node_instance)
        return node_instance

    def connect(self, connection: Connection) -> None:
        """Attach a transport connection and begin the RMFP/1.1 handshake.

        If another connection is already active on this client, it is
        disconnected first. For :class:`~apx.transport.socket.SocketConnection`
        instances, this method opens the socket and starts the background I/O
        thread. For an already-open :class:`~apx.transport.test_connection.TestConnection`,
        the handshake starts immediately.

        Args:
            connection: Transport connection instance to attach.
        """
        if self._state.connection is not None:
            self.disconnect()

        auto_reconnect = (
            isinstance(connection, SocketConnection) and connection.reconnect_config.enabled
        )
        with self._state.cond:
            self._state.connection = connection
            self._state.auto_reconnect = auto_reconnect

        self._file_manager.set_send_handler(connection.send)
        connection.set_connect_handler(self._handle_transport_connected)
        connection.set_receive_handler(self._file_manager.feed)
        connection.set_disconnect_handler(self._handle_transport_disconnected)

        if isinstance(connection, SocketConnection):
            connection.connect()
        elif connection.is_connected:
            self._handle_transport_connected()

    def connect_tcp(
        self,
        address: str,
        port: int,
        *,
        tcp_nodelay: bool = True,
        timeout: float = DEFAULT_CONNECT_TIMEOUT,
        reconnect: bool | ReconnectConfig = False,
        reconnect_interval: float = 1.0,
        max_reconnect_delay: float | None = None,
        max_reconnect_attempts: int | None = None,
    ) -> bool:
        """Connect to an APX server over TCP/IP.

        Opens the TCP socket, starts the background selector I/O thread, and
        initiates the RemoteFile v1.1 greeting handshake. Call
        :meth:`wait_connected` if you need to block until the server accepts
        the handshake.

        Args:
            address: Server hostname or IP address (for example ``"127.0.0.1"``).
            port: Server TCP port number (for example ``5000``).
            tcp_nodelay: Enable ``TCP_NODELAY`` (disable Nagle's algorithm) for
                low-latency signal updates. Defaults to ``True``.
            timeout: Socket connect timeout in seconds. Defaults to
                ``DEFAULT_CONNECT_TIMEOUT`` (5.0 s).
            reconnect: Pass ``True`` to automatically reconnect after unexpected
                disconnects, or pass a :class:`~apx.transport.socket.ReconnectConfig`
                for full control. Defaults to ``False``.
            reconnect_interval: Initial delay in seconds between reconnect
                attempts when ``reconnect=True``. Defaults to ``1.0``.
            max_reconnect_delay: Optional upper bound in seconds for exponential
                backoff when ``reconnect=True``. ``None`` keeps a fixed delay.
            max_reconnect_attempts: Optional maximum number of reconnect
                attempts before giving up. ``None`` retries indefinitely.

        Returns:
            ``True`` once the TCP connection is established and the handshake
            has started.

        Raises:
            OSError: If the initial TCP connection fails or times out.
        """
        reconnect_cfg = _build_reconnect_config(
            reconnect, reconnect_interval, max_reconnect_delay, max_reconnect_attempts
        )
        conn = TcpConnection(
            address,
            port,
            tcp_nodelay=tcp_nodelay,
            connect_timeout=timeout,
            reconnect=reconnect_cfg,
        )
        self.connect(conn)
        return True

    def connect_unix(
        self,
        socket_path: str,
        *,
        timeout: float = DEFAULT_CONNECT_TIMEOUT,
        reconnect: bool | ReconnectConfig = False,
        reconnect_interval: float = 1.0,
        max_reconnect_delay: float | None = None,
        max_reconnect_attempts: int | None = None,
    ) -> bool:
        """Connect to an APX server over a POSIX UNIX domain socket.

        Opens the UNIX stream socket, starts the background selector I/O thread,
        and initiates the RemoteFile v1.1 greeting handshake. Call
        :meth:`wait_connected` if you need to block until the server accepts
        the handshake.

        Args:
            socket_path: Filesystem path to the server UNIX domain socket
                (for example ``"/tmp/apx_server.socket"``).
            timeout: Socket connect timeout in seconds. Defaults to
                ``DEFAULT_CONNECT_TIMEOUT`` (5.0 s).
            reconnect: Pass ``True`` to automatically reconnect after unexpected
                disconnects, or pass a :class:`~apx.transport.socket.ReconnectConfig`
                for full control. Defaults to ``False``.
            reconnect_interval: Initial delay in seconds between reconnect
                attempts when ``reconnect=True``. Defaults to ``1.0``.
            max_reconnect_delay: Optional upper bound in seconds for exponential
                backoff when ``reconnect=True``. ``None`` keeps a fixed delay.
            max_reconnect_attempts: Optional maximum number of reconnect
                attempts before giving up. ``None`` retries indefinitely.

        Returns:
            ``True`` once the UNIX socket connection is established and the
            handshake has started.

        Raises:
            NotImplementedError: On platforms without ``AF_UNIX`` support.
            OSError: If the initial socket connection fails or times out.
        """
        reconnect_cfg = _build_reconnect_config(
            reconnect, reconnect_interval, max_reconnect_delay, max_reconnect_attempts
        )
        conn = UnixConnection(
            socket_path,
            connect_timeout=timeout,
            reconnect=reconnect_cfg,
        )
        self.connect(conn)
        return True

    def disconnect(self) -> None:
        """Disconnect from the APX server, stop background threads, and wake any waiters.

        Cancels any active reconnect loop, closes the transport connection,
        resets session state and port connection counts, and unblocks any
        threads waiting in :meth:`wait_connected` or :meth:`wait_for_port`.
        """
        with self._state.cond:
            conn = self._state.connection
            self._state.connection = None
            self._state.auto_reconnect = False

        if conn is not None:
            conn.set_disconnect_handler(None)
            conn.set_receive_handler(None)
            conn.set_connect_handler(None)
            conn.close()

        self._file_manager.reset_session()
        self._node_manager.reset_connection_counts()
        self._file_manager.set_send_handler(None)

        with self._state.cond:
            self._state.cond.notify_all()

    def stop(self) -> None:
        """Alias for ``disconnect()`` (compatible with py-apx v0.4.x)."""
        self.disconnect()

    def _resolve_node(self, node_name: str | None) -> NodeInstance:
        """Resolve an optional node name to an attached NodeInstance."""
        if node_name is not None:
            found = self._node_manager.find_node(node_name)
            if found is None:
                raise KeyError(f"node '{node_name}' is not attached")
            return found
        nodes = self._node_manager.nodes
        if not nodes:
            raise RuntimeError("no APX node is attached to this client")
        if len(nodes) > 1:
            raise ValueError("multiple nodes attached; specify the 'node' parameter explicitly")
        return nodes[0]

    def _resolve_port(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        node_name: str | None = None,
        *,
        prefer_provide: bool = False,
    ) -> tuple[NodeInstance, PortInstance]:
        """Resolve a port name, PortInstance, model Port, or integer ID to ``(NodeInstance, PortInstance)``."""
        if isinstance(identifier, PortInstance):
            for ni in self._node_manager.nodes:
                if ni.find_port(identifier.name) is identifier:
                    return ni, identifier
            raise ValueError(f"port '{identifier.name}' does not belong to this client")

        ni = self._resolve_node(node_name)
        if isinstance(identifier, str):
            port = ni.find_port(identifier)
            if port is None:
                raise KeyError(f"port '{identifier}' not found in node '{ni.name}'")
            return ni, port

        if isinstance(identifier, apx_model.Port):
            port = ni.find_port(identifier.name)
            if port is None:
                raise KeyError(f"port '{identifier.name}' not found in node '{ni.name}'")
            return ni, port

        if isinstance(identifier, int) and not isinstance(identifier, bool):
            primary = ni.provide_ports if prefer_provide else ni.require_ports
            secondary = ni.require_ports if prefer_provide else ni.provide_ports
            if 0 <= identifier < len(primary):
                return ni, primary[identifier]
            if not prefer_provide and 0 <= identifier < len(secondary):
                return ni, secondary[identifier]
            raise IndexError(f"port ID {identifier} out of range for node '{ni.name}'")

        raise TypeError(f"unsupported port identifier type: {type(identifier).__name__}")

    def find(self, name: str, *, node: str | None = None) -> PortInstance | None:
        """Find a port by name across attached nodes.

        Args:
            name: Port name to look up.
            node: Optional node name to restrict the search. When omitted, all
                attached nodes are searched in attachment order.

        Returns:
            The matching :class:`~apx.runtime.node_instance.PortInstance`, or ``None``
            if not found.
        """
        if node is not None:
            return self._node_manager.find_port(node, name)
        for ni in self._node_manager.nodes:
            port = ni.find_port(name)
            if port is not None:
                return port
        return None

    def read(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        *,
        node: str | None = None,
    ) -> Any:
        """Read and unpack the current value of a require or provide port.

        Reads the port's latest in-memory buffer and unpacks it into a Python
        value (``int``, ``float``, ``str``, ``bytes``, ``list``, or ``dict``
        depending on the port's APX data signature).

        Args:
            identifier: Port name, :class:`~apx.runtime.node_instance.PortInstance`,
                :class:`~apx.model.Port`, or integer port ID.
            node: Node name, required only when multiple nodes are attached and
                ``identifier`` is not a :class:`~apx.runtime.node_instance.PortInstance`.

        Returns:
            The unpacked Python value of the port.

        Raises:
            KeyError: If the named node or port is not found.
            ValueError: If multiple nodes are attached and ``node`` is omitted.
            RuntimeError: If no node is attached to this client.
            IndexError: If an integer port ID is out of range.
        """
        ni, port = self._resolve_port(identifier, node_name=node, prefer_provide=False)
        return ni.read_port(port)

    def write(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        value: Any,
        *,
        node: str | None = None,
    ) -> None:
        """Pack and transmit a new value for a provide port.

        Serializes ``value`` into the node's ``.out`` buffer and sends the
        changed byte slice to the server if the ``.out`` file is open.

        Args:
            identifier: Provide-port name, :class:`~apx.runtime.node_instance.PortInstance`,
                :class:`~apx.model.Port`, or integer provide-port ID.
            value: Python value matching the port's APX data signature.
            node: Node name, required only when multiple nodes are attached and
                ``identifier`` is not a :class:`~apx.runtime.node_instance.PortInstance`.

        Raises:
            ValueError: If ``identifier`` resolves to a require port, or if
                multiple nodes are attached and ``node`` is omitted.
            KeyError: If the named node or port is not found.
            RuntimeError: If no node is attached to this client.
            IndexError: If an integer port ID is out of range.
        """
        ni, port = self._resolve_port(identifier, node_name=node, prefer_provide=True)
        if not port.is_provide:
            raise ValueError(f"cannot write to require port '{ni.name}.{port.name}'")
        ni.write_port(port, value)

    def set_port_callbacks(
        self,
        callbacks: Mapping[str, Callable[[Any], None]],
        *,
        node: str | None = None,
    ) -> None:
        """Register dedicated per-require-port callbacks resolved to O(1) port IDs.

        Each callback is invoked with the unpacked port value whenever new data
        arrives for that require port. Callbacks are stored in a list indexed
        by integer ``port_id`` for O(1) dispatch without dictionary lookups on
        the receive hot path.

        Args:
            callbacks: Mapping of ``port_name -> callback(value)``.
            node: Node name, required only when multiple nodes are attached.

        Raises:
            KeyError: If any port name (or ``node``) is not found.
            ValueError: If a named port is a provide port instead of a require
                port, or if multiple nodes are attached and ``node`` is omitted.
        """
        ni = self._resolve_node(node)
        with self._state.cond:
            table = self._state.tables[id(ni)]
            for port_name, fn in callbacks.items():
                port = ni.find_port(port_name)
                if port is None:
                    raise KeyError(f"port '{port_name}' not found in node '{ni.name}'")
                if not port.is_require:
                    raise ValueError(f"port '{ni.name}.{port_name}' is a provide port, not a require port")
                table.require_data[port.port_id] = fn

    @overload
    def on_port(
        self,
        port_name: str,
        callback: None = None,
        *,
        node: str | None = None,
    ) -> Callable[[Callable[[Any], None]], Callable[[Any], None]]: ...

    @overload
    def on_port(
        self,
        port_name: str,
        callback: Callable[[Any], None],
        *,
        node: str | None = None,
    ) -> None: ...

    def on_port(
        self,
        port_name: str,
        callback: Callable[[Any], None] | None = None,
        *,
        node: str | None = None,
    ) -> Callable[[Callable[[Any], None]], Callable[[Any], None]] | None:
        """Register a dedicated callback for one require port.

        Can be used either as a direct call or as a decorator:

        .. code-block:: python

            # Direct call
            client.on_port("VehicleSpeed", handle_speed)

            # Decorator
            @client.on_port("VehicleSpeed")
            def handle_speed(value):
                print(value)

        Args:
            port_name: Name of the require port to observe.
            callback: Optional callback receiving the unpacked value. Omit to
                use ``on_port`` as a decorator.
            node: Node name, required only when multiple nodes are attached.

        Returns:
            ``None`` when ``callback`` is provided directly, or a decorator
            function when ``callback`` is omitted.

        Raises:
            KeyError: If ``port_name`` (or ``node``) is not found.
            ValueError: If ``port_name`` is a provide port.
        """
        def _register(fn: Callable[[Any], None]) -> Callable[[Any], None]:
            self.set_port_callbacks({port_name: fn}, node=node)
            return fn

        if callback is not None:
            _register(callback)
            return None
        return _register

    def on_data(
        self,
        callback: Callable[[PortInstance, Any], None],
    ) -> Callable[[PortInstance, Any], None]:
        """Register an optional catch-all callback invoked for every require-port update.

        Can be used directly or as a decorator. If a port also has a dedicated
        callback registered via :meth:`on_port` or :meth:`set_port_callbacks`,
        the per-port callback runs first, followed by this catch-all callback.

        Args:
            callback: Callable receiving ``(port_instance, value)``.

        Returns:
            The registered ``callback`` (so ``on_data`` works as a decorator).
        """
        with self._state.cond:
            self._state.on_data_cb = callback
        return callback

    def set_port_count_callbacks(
        self,
        callbacks: Mapping[str, Callable[[int], None]],
        *,
        node: str | None = None,
    ) -> None:
        """Register dedicated per-port ``.cin``/``.cout`` count-change callbacks.

        Each callback is invoked with the updated remote connection count
        whenever the server updates the port's entry in ``.cin`` (for require
        ports) or ``.cout`` (for provide ports).

        Args:
            callbacks: Mapping of ``port_name -> callback(count)``.
            node: Node name, required only when multiple nodes are attached.

        Raises:
            KeyError: If any port name (or ``node``) is not found.
            ValueError: If multiple nodes are attached and ``node`` is omitted.
        """
        ni = self._resolve_node(node)
        with self._state.cond:
            table = self._state.tables[id(ni)]
            for port_name, fn in callbacks.items():
                port = ni.find_port(port_name)
                if port is None:
                    raise KeyError(f"port '{port_name}' not found in node '{ni.name}'")
                if port.is_require:
                    table.require_count[port.port_id] = fn
                else:
                    table.provide_count[port.port_id] = fn

    @overload
    def on_port_count(
        self,
        port_or_callback: Callable[[PortInstance, int], None],
        callback: None = None,
        *,
        node: str | None = None,
    ) -> Callable[[PortInstance, int], None]: ...

    @overload
    def on_port_count(
        self,
        port_or_callback: str,
        callback: None = None,
        *,
        node: str | None = None,
    ) -> Callable[[Callable[[int], None]], Callable[[int], None]]: ...

    @overload
    def on_port_count(
        self,
        port_or_callback: str,
        callback: Callable[[int], None],
        *,
        node: str | None = None,
    ) -> None: ...

    def on_port_count(
        self,
        port_or_callback: str | Callable[[PortInstance, int], None],
        callback: Callable[[int], None] | None = None,
        *,
        node: str | None = None,
    ) -> Callable[..., Any] | None:
        """Register a per-port or catch-all ``.cin``/``.cout`` connection-count callback.

        Supports three calling styles:

        .. code-block:: python

            # 1. Per-port direct call
            client.on_port_count("VehicleSpeed", lambda count: print(count))

            # 2. Per-port decorator
            @client.on_port_count("VehicleSpeed")
            def on_speed_count(count: int) -> None:
                print(count)

            # 3. Catch-all decorator or direct call (receives PortInstance and count)
            @client.on_port_count
            def on_any_count(port, count: int) -> None:
                print(port.name, count)

        Args:
            port_or_callback: Either a port name (to watch a single port) or a
                catch-all callable accepting ``(port_instance, count)``.
            callback: Optional per-port callback accepting ``(count,)`` when
                ``port_or_callback`` is a port name.
            node: Node name, required only when multiple nodes are attached and
                watching a single port by name.

        Returns:
            The registered callback (catch-all mode), a decorator function
            (per-port decorator mode), or ``None`` (per-port direct mode).
        """
        if callable(port_or_callback):
            with self._state.cond:
                self._state.on_port_count_cb = port_or_callback
            return port_or_callback

        port_name = port_or_callback

        def _register(fn: Callable[[int], None]) -> Callable[[int], None]:
            self.set_port_count_callbacks({port_name: fn}, node=node)
            return fn

        if callback is not None:
            _register(callback)
            return None
        return _register

    def on_connected(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback invoked when the RMFP/1.1 handshake completes.

        Works both as a direct call and as a decorator. Re-fires on each
        successful reconnect when auto-reconnect is enabled.

        Args:
            callback: Zero-argument callable invoked after ``AcceptHeaderCmd``.

        Returns:
            The registered ``callback``.
        """
        with self._state.cond:
            self._state.on_connected_cb = callback
        return callback

    def on_disconnected(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Register a callback invoked when the connection drops unexpectedly.

        Works both as a direct call and as a decorator.

        Args:
            callback: Zero-argument callable invoked on transport disconnect.

        Returns:
            The registered ``callback``.
        """
        with self._state.cond:
            self._state.on_disconnected_cb = callback
        return callback

    def on_error(self, callback: Callable[[int, str], None]) -> Callable[[int, str], None]:
        """Register a callback invoked when the server sends an ``RMF_CMD_NACK`` error.

        Works both as a direct call and as a decorator.

        Args:
            callback: Callable receiving ``(error_code, name)``, where
                ``error_code`` is an integer from :class:`apx.base.Result` and
                ``name`` is the related file or resource name (if any).

        Returns:
            The registered ``callback``.
        """
        with self._state.cond:
            self._state.on_error_cb = callback
        return callback

    def get_port_count(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        *,
        node: str | None = None,
    ) -> int:
        """Return the current remote connection count from ``.cin`` or ``.cout``.

        For a require port, this is the number of remote providers currently
        connected to it (from ``.cin``). For a provide port, this is the number
        of remote consumers subscribed to it (from ``.cout``).

        Args:
            identifier: Port name, :class:`~apx.runtime.node_instance.PortInstance`,
                :class:`~apx.model.Port`, or integer port ID.
            node: Node name, required only when multiple nodes are attached and
                ``identifier`` is not a :class:`~apx.runtime.node_instance.PortInstance`.

        Returns:
            Current non-negative connection count (``0`` when unconnected).
        """
        ni, port = self._resolve_port(identifier, node_name=node)
        return ni.get_port_count(port)

    def is_port_connected(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        *,
        node: str | None = None,
    ) -> bool:
        """Return ``True`` if at least one remote peer is connected to the given port.

        Equivalent to ``self.get_port_count(identifier, node=node) > 0``.

        Args:
            identifier: Port name, :class:`~apx.runtime.node_instance.PortInstance`,
                :class:`~apx.model.Port`, or integer port ID.
            node: Node name, required only when multiple nodes are attached and
                ``identifier`` is not a :class:`~apx.runtime.node_instance.PortInstance`.

        Returns:
            ``True`` if the port's ``.cin``/``.cout`` count is greater than 0.
        """
        return self.get_port_count(identifier, node=node) > 0

    def wait_connected(self, timeout: float | None = None) -> bool:
        """Block until the RMFP/1.1 handshake completes.

        Args:
            timeout: Maximum time in seconds to wait. ``None`` waits
                indefinitely until connected or disconnected.

        Returns:
            ``True`` once connected, or ``False`` if ``timeout`` elapses or the
            client disconnects (when auto-reconnect is disabled).
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._state.cond:
            while not self.is_connected:
                if self._state.connection is None:
                    return False
                if not self._state.connection.is_connected and not self._state.auto_reconnect:
                    return False
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._state.cond.wait(timeout=remaining)
            return True

    def wait_for_port(
        self,
        identifier: str | PortInstance | apx_model.Port | int,
        *,
        min_count: int = 1,
        timeout: float | None = None,
        node: str | None = None,
    ) -> bool:
        """Block until a port's ``.cin``/``.cout`` connection count reaches ``min_count``.

        Useful during startup when you want to wait until a remote producer or
        consumer has attached to a specific port before reading or writing.

        Args:
            identifier: Port name, :class:`~apx.runtime.node_instance.PortInstance`,
                :class:`~apx.model.Port`, or integer port ID.
            min_count: Minimum number of connected remote peers required.
                Defaults to ``1``.
            timeout: Maximum time in seconds to wait. ``None`` waits
                indefinitely until the count is reached or the client
                disconnects.
            node: Node name, required only when multiple nodes are attached and
                ``identifier`` is not a :class:`~apx.runtime.node_instance.PortInstance`.

        Returns:
            ``True`` once the port count is at least ``min_count``, or
            ``False`` if ``timeout`` elapses or the client disconnects (when
            auto-reconnect is disabled).
        """
        ni, port = self._resolve_port(identifier, node_name=node)
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._state.cond:
            while ni.get_port_count(port) < min_count:
                conn = self._state.connection
                if conn is None or (not conn.is_connected and not self._state.auto_reconnect):
                    return False
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self._state.cond.wait(timeout=remaining)
            return True

    def _handle_transport_connected(self) -> None:
        """Start the RMFP/1.1 greeting handshake when transport connects or reconnects."""
        self._file_manager.start_handshake()

    def _handle_handshake_connected(self, _connection_id: int) -> None:
        """Notify waiters and ``on_connected`` callback once ``AcceptHeaderCmd`` arrives."""
        with self._state.cond:
            cb = self._state.on_connected_cb
            self._state.cond.notify_all()
        if cb is not None:
            cb()

    def _handle_transport_disconnected(self) -> None:
        """Reset session and port counts on disconnect, notify callback, and wake waiters."""
        self._file_manager.reset_session()
        self._node_manager.reset_connection_counts()
        with self._state.cond:
            cb = self._state.on_disconnected_cb
            self._state.cond.notify_all()
        if cb is not None:
            cb()

    def _handle_nack(self, error_code: int, name: str) -> None:
        """Forward server NACK notifications to ``on_error`` callback."""
        with self._state.cond:
            cb = self._state.on_error_cb
        if cb is not None:
            cb(error_code, name)

    def _handle_require_port_data(
        self,
        node_instance: NodeInstance,
        port_instance: PortInstance,
        value: Any,
    ) -> None:
        """Dispatch incoming require-port updates via O(1) port-ID lookup."""
        with self._state.cond:
            table = self._state.tables.get(id(node_instance))
            port_cb = table.require_data[port_instance.port_id] if table is not None else None
            global_cb = self._state.on_data_cb

        if port_cb is not None:
            port_cb(value)
        if global_cb is not None:
            global_cb(port_instance, value)

    def _handle_port_count_changed(
        self,
        node_instance: NodeInstance,
        port_instance: PortInstance,
        count: int,
    ) -> None:
        """Dispatch `.cin`/`.cout` count changes via O(1) port-ID lookup and wake waiters."""
        with self._state.cond:
            table = self._state.tables.get(id(node_instance))
            port_cb: Callable[[int], None] | None = None
            if table is not None:
                cb_list = table.require_count if port_instance.is_require else table.provide_count
                port_cb = cb_list[port_instance.port_id]
            global_cb = self._state.on_port_count_cb
            self._state.cond.notify_all()

        if port_cb is not None:
            port_cb(count)
        if global_cb is not None:
            global_cb(port_instance, count)

    def __enter__(self) -> Client:
        return self

    def __exit__(self, _exc_type: object, _exc_value: object, _traceback: object) -> None:
        self.stop()
