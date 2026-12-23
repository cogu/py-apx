"""In-memory deterministic transport connection for unit testing."""
from __future__ import annotations

from typing import Any, Callable

from apx.remotefile.file_manager import FileManager
from apx.remotefile.protocol import (
    CMD_AREA_START_ADDRESS,
    AddressHeader,
    Command,
    Greeting,
    decode_command,
    decode_data_message,
    decode_frame,
    encode_command_message,
    encode_message,
)
from apx.transport.base import Connection


class TestConnection(Connection):
    """In-memory connection for deterministic unit tests and offline demos.

    Records every byte transmitted by a :class:`~apx.client.Client` or
    :class:`~apx.remotefile.file_manager.FileManager` and provides helpers to
    pop decoded RemoteFile v1.1 frames/commands and inject simulated server
    responses synchronously without opening real sockets or threads.

    Args:
        header_size: NumHeader bit width (``16`` or ``32``) used when encoding
            and decoding frames. Defaults to ``32``.

    Raises:
        ValueError: If ``header_size`` is not ``16`` or ``32``.

    Example:
        .. code-block:: python

            import apx
            from apx.remotefile import AcceptHeaderCmd
            from apx.transport import TestConnection

            conn = TestConnection()
            client = apx.Client(apx.Node("Demo"))
            client.connect(conn)
            greeting = conn.pop_sent_greeting()
            conn.receive_command(AcceptHeaderCmd(connection_id=1))
            assert client.is_connected
    """

    __test__ = False

    def __init__(self, header_size: int = 32) -> None:
        if header_size not in (16, 32):
            raise ValueError(f"unsupported header_size: {header_size} (expected 16 or 32)")
        self._header_size = header_size
        self._connected = True
        self._tx_buffer = bytearray()
        self._connect_handler: Callable[[], None] | None = None
        self._receive_handler: Callable[[bytes], Any] | None = None
        self._disconnect_handler: Callable[[], None] | None = None

    @property
    def is_connected(self) -> bool:
        """Return True while the simulated connection is active."""
        return self._connected

    @property
    def sent_bytes(self) -> bytes:
        """Return a snapshot of all unconsumed outgoing bytes sent by the client."""
        return bytes(self._tx_buffer)

    def send(self, data: bytes) -> None:
        """Record outgoing bytes from the client.

        Args:
            data: Raw wire bytes sent by the client.

        Raises:
            ConnectionError: If the simulated connection is closed.
        """
        if not self._connected:
            raise ConnectionError("cannot send on a closed TestConnection")
        self._tx_buffer.extend(data)

    def set_connect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register the handler notified when the simulated connection connects or reconnects.

        Args:
            handler: Zero-argument callback, or ``None`` to clear.
        """
        self._connect_handler = handler

    def set_receive_handler(self, handler: Callable[[bytes], Any] | None) -> None:
        """Register the handler that receives incoming wire bytes.

        Args:
            handler: Callback accepting incoming ``bytes``, or ``None`` to clear.
        """
        self._receive_handler = handler

    def set_disconnect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register the handler notified when the connection closes.

        Args:
            handler: Zero-argument callback, or ``None`` to clear.
        """
        self._disconnect_handler = handler

    def attach_file_manager(self, file_manager: FileManager) -> None:
        """Wire a :class:`~apx.remotefile.file_manager.FileManager` directly to this connection.

        Args:
            file_manager: FileManager whose send/receive callbacks will be bound
                to this ``TestConnection``.
        """
        file_manager.set_send_handler(self.send)
        self.set_receive_handler(file_manager.feed)

    def receive(self, data: bytes | bytearray) -> None:
        """Push raw incoming wire bytes into the registered receive handler.

        Args:
            data: Raw bytes simulating server-to-client wire traffic.

        Raises:
            ConnectionError: If the simulated connection is closed.
        """
        if not self._connected:
            raise ConnectionError("cannot receive on a closed TestConnection")
        if self._receive_handler is not None:
            self._receive_handler(bytes(data))

    def receive_command(self, cmd: Command) -> None:
        """Encode and deliver a RemoteFile control command as if sent by the server.

        Args:
            cmd: Command dataclass (for example ``AcceptHeaderCmd`` or
                ``OpenFileCmd``).
        """
        self.receive(encode_command_message(cmd, header_size=self._header_size))

    def receive_data(
        self,
        address: int,
        payload: bytes | bytearray,
        more_bit: bool = False,
    ) -> None:
        """Encode and deliver a RemoteFile binary data write as if sent by the server.

        Args:
            address: RemoteFile byte address to write to.
            payload: Raw binary payload bytes.
            more_bit: Set ``True`` to mark a non-final fragment in a multi-frame
                write. Defaults to ``False``.
        """
        self.receive(encode_message(address, payload, more_bit=more_bit, header_size=self._header_size))

    def pop_sent_bytes(self) -> bytes:
        """Return and clear all currently buffered outgoing raw bytes.

        Returns:
            All bytes sent since the last pop.
        """
        data = bytes(self._tx_buffer)
        self._tx_buffer.clear()
        return data

    def pop_sent_frames(self) -> list[bytes]:
        """Extract and remove all complete NumHeader-framed payloads sent by the client.

        Returns:
            List of raw frame payloads in transmission order. Any trailing
            incomplete frame remains buffered.
        """
        frames: list[bytes] = []
        offset = 0
        end = len(self._tx_buffer)
        while offset < end:
            consumed, payload = decode_frame(
                self._tx_buffer,
                offset=offset,
                end=end,
                header_size=self._header_size,
            )
            if consumed == 0 or payload is None:
                break
            offset += consumed
            frames.append(payload)
        if offset > 0:
            del self._tx_buffer[:offset]
        return frames

    def pop_sent_greeting(self) -> Greeting:
        """Extract and decode the next sent frame as an RMFP/1.1 greeting.

        Returns:
            Decoded :class:`~apx.remotefile.protocol.Greeting`.

        Raises:
            AssertionError: If no complete sent frame is buffered.
        """
        payload = self.pop_next_frame()
        if payload is None:
            raise AssertionError("no sent frames available")
        return Greeting.decode(payload)

    def pop_next_frame(self) -> bytes | None:
        """Extract and remove a single NumHeader-framed payload.

        Returns:
            The decoded frame payload, or ``None`` if no complete frame is
            buffered.
        """
        consumed, payload = decode_frame(self._tx_buffer, offset=0, end=len(self._tx_buffer),
                                         header_size=self._header_size)
        if consumed == 0 or payload is None:
            return None
        del self._tx_buffer[:consumed]
        return payload

    def pop_next_message(self) -> tuple[AddressHeader, bytes] | None:
        """Extract and decode the next binary RemoteFile message.

        Returns:
            Tuple of ``(AddressHeader, body)``, or ``None`` if no complete frame
            is buffered.
        """
        payload = self.pop_next_frame()
        if payload is None:
            return None
        return decode_data_message(payload)

    def pop_next_command(self) -> Command | None:
        """Extract and decode the next sent control-area command.

        Returns:
            Decoded RemoteFile command dataclass, or ``None`` if no complete
            frame is buffered.

        Raises:
            ValueError: If the next buffered message is not addressed to the
                RemoteFile control area (``0x3FFFFC00``).
        """
        msg = self.pop_next_message()
        if msg is None:
            return None
        addr_header, body = msg
        if addr_header.address != CMD_AREA_START_ADDRESS:
            raise ValueError(
                f"expected control-area message at 0x{CMD_AREA_START_ADDRESS:X}, "
                f"got 0x{addr_header.address:X}"
            )
        return decode_command(body)

    def reconnect(self) -> None:
        """Mark the simulated connection open again for reconnect tests."""
        self._connected = True
        self._tx_buffer.clear()
        if self._connect_handler is not None:
            self._connect_handler()

    def simulate_disconnect(self) -> None:
        """Simulate a remote disconnect and invoke the disconnect handler."""
        if self._connected:
            self._connected = False
            if self._disconnect_handler is not None:
                self._disconnect_handler()

    def close(self) -> None:
        """Close the simulated connection."""
        self.simulate_disconnect()
