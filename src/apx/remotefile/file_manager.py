"""Decoupled RemoteFile v1.1 FileManager state machine.

Handles greeting handshake, file publication/revocation, open/close lifecycle,
outgoing fragmentation, incoming frame extraction and fragment reassembly,
and NACK/protocol error reporting without direct OS socket dependencies.
"""
from __future__ import annotations

from typing import Callable

from apx.remotefile.file import File
from apx.remotefile.file_map import FileMap
from apx.remotefile.protocol import (
    CMD_AREA_SIZE,
    CMD_AREA_START_ADDRESS,
    INVALID_ADDRESS,
    AcceptHeaderCmd,
    AckCmd,
    CloseFileCmd,
    Command,
    FileInfo,
    Greeting,
    HeartbeatRequestCmd,
    HeartbeatResponseCmd,
    NackCmd,
    OpenFileCmd,
    PingRequestCmd,
    PingResponseCmd,
    PublishFileCmd,
    RevokeFileCmd,
    decode_command,
    decode_data_message,
    decode_frame,
    encode_command_message,
    encode_greeting_message,
    encode_message,
)

DEFAULT_MAX_CHUNK_SIZE = 1024
DEFAULT_MAX_RECEIVE_SIZE = 16 * 1024 * 1024


class _FragmentReceiver:
    """Reassembles fragmented RemoteFile writes across ``MORE_BIT = 1`` packets."""

    def __init__(self, max_receive_size: int = DEFAULT_MAX_RECEIVE_SIZE) -> None:
        self._max_receive_size = max_receive_size
        self._start_address: int = INVALID_ADDRESS
        self._buffer = bytearray()

    @property
    def is_active(self) -> bool:
        """Return True if a multi-fragment reception is currently in progress."""
        return self._start_address != INVALID_ADDRESS

    def reset(self) -> None:
        """Discard any in-progress fragmented write."""
        self._start_address = INVALID_ADDRESS
        self._buffer.clear()

    def write(self, address: int, data: bytes, more_bit: bool) -> tuple[int, bytes] | None:
        """Process one incoming data packet.

        Returns:
            ``(start_address, assembled_bytes)`` when ``more_bit`` is False,
            or ``None`` while awaiting further fragments.

        Raises:
            ValueError: On non-contiguous fragment addresses or buffer limit exceeded.
        """
        if self._start_address == INVALID_ADDRESS:
            if len(data) > self._max_receive_size:
                raise ValueError(f"write size {len(data)} exceeds maximum {self._max_receive_size}")
            if not more_bit:
                return address, data
            self._start_address = address
            self._buffer.clear()
            self._buffer.extend(data)
            return None

        expected_address = self._start_address + len(self._buffer)
        if address != expected_address:
            self.reset()
            raise ValueError(
                f"non-contiguous fragment address: expected 0x{expected_address:X}, got 0x{address:X}"
            )
        if len(self._buffer) + len(data) > self._max_receive_size:
            self.reset()
            raise ValueError(f"reassembled write exceeds maximum {self._max_receive_size}")

        self._buffer.extend(data)
        if more_bit:
            return None

        start_addr = self._start_address
        assembled = bytes(self._buffer)
        self.reset()
        return start_addr, assembled


class FileManager:
    """Decoupled RemoteFile v1.1 protocol state machine for an APX client."""

    def __init__(
        self,
        send_handler: Callable[[bytes], None] | None = None,
        header_size: int = 32,
        max_chunk_size: int = DEFAULT_MAX_CHUNK_SIZE,
        max_receive_size: int = DEFAULT_MAX_RECEIVE_SIZE,
    ) -> None:
        if header_size not in (16, 32):
            raise ValueError(f"unsupported header_size: {header_size} (expected 16 or 32)")
        if max_chunk_size <= 0:
            raise ValueError("max_chunk_size must be positive")
        if max_receive_size <= 0:
            raise ValueError("max_receive_size must be positive")

        self._send_handler = send_handler
        self._header_size = header_size
        self._max_chunk_size = max_chunk_size
        self._local_files = FileMap(is_remote=False)
        self._remote_files = FileMap(is_remote=True)
        self._rx_stream = bytearray()
        self._rx_fragments = _FragmentReceiver(max_receive_size=max_receive_size)
        self._connection_id: int | None = None
        self._is_connected = False

        # Lifecycle & protocol event callbacks
        self.on_connected: Callable[[int], None] | None = None
        self.on_remote_file_published: Callable[[File], None] | None = None
        self.on_remote_file_revoked: Callable[[File], None] | None = None
        self.on_nack: Callable[[int, str], None] | None = None
        self.on_protocol_error: Callable[[str], None] | None = None

    @property
    def header_size(self) -> int:
        """Return the NumHeader size in bits (16 or 32)."""
        return self._header_size

    @property
    def local_files(self) -> FileMap:
        """Return the local FileMap (files owned by this peer)."""
        return self._local_files

    @property
    def remote_files(self) -> FileMap:
        """Return the remote FileMap (files owned by the remote peer)."""
        return self._remote_files

    @property
    def is_connected(self) -> bool:
        """Return True once the RMFP/1.1 handshake has been accepted."""
        return self._is_connected

    @property
    def connection_id(self) -> int | None:
        """Return the server-assigned 32-bit connection ID, or None before handshake."""
        return self._connection_id

    def set_send_handler(self, handler: Callable[[bytes], None] | None) -> None:
        """Set or replace the outgoing byte-transmission callback."""
        self._send_handler = handler

    def _emit_bytes(self, data: bytes) -> None:
        """Send raw framed bytes through the registered send handler."""
        if self._send_handler is None:
            raise RuntimeError("FileManager has no send_handler configured")
        self._send_handler(data)

    def _emit_command(self, cmd: Command) -> None:
        """Encode and transmit a RemoteFile control command."""
        self._emit_bytes(encode_command_message(cmd, header_size=self._header_size))

    def _report_protocol_error(self, message: str) -> None:
        """Report a non-fatal protocol violation via ``on_protocol_error``."""
        if self.on_protocol_error is not None:
            self.on_protocol_error(message)

    def start_handshake(self) -> None:
        """Reset session state and transmit the RMFP/1.1 greeting header."""
        self.reset_session()
        greeting = Greeting(message_size=self._header_size)
        self._emit_bytes(encode_greeting_message(greeting, header_size=self._header_size))

    def reset_session(self) -> None:
        """Reset per-session state while preserving registered local files.

        Remote files are notified of revocation and cleared, local files are
        marked closed (ready to be re-published upon reconnect), and receive
        buffers are flushed.
        """
        self._is_connected = False
        self._connection_id = None
        self._rx_stream.clear()
        self._rx_fragments.reset()

        for local_file in self._local_files:
            local_file.close()

        for remote_file in self._remote_files.files:
            remote_file.notify_revoke()
        self._remote_files.clear()

    def create_local_file(self, file_info: FileInfo) -> File:
        """Register a local file and publish it immediately if connected."""
        local_file = self._local_files.add(file_info)
        if self._is_connected:
            self._emit_command(PublishFileCmd(local_file.file_info))
        return local_file

    def publish_local_files(self) -> None:
        """Transmit ``PublishFileCmd`` for every currently registered local file."""
        for local_file in self._local_files:
            self._emit_command(PublishFileCmd(local_file.file_info))

    def revoke_local_file(self, file_or_address: File | int) -> File | None:
        """Remove a local file and announce revocation if connected."""
        removed = self._local_files.remove(file_or_address)
        if removed is not None:
            removed.notify_revoke()
            if self._is_connected:
                self._emit_command(RevokeFileCmd(removed.address))
        return removed

    def open_remote_file(self, file_or_address: File | int) -> File:
        """Open a remote file and transmit ``OpenFileCmd``."""
        if isinstance(file_or_address, File):
            remote_file = self._remote_files.find_by_start_address(file_or_address.address)
            if remote_file is not file_or_address:
                raise ValueError(f"remote file {file_or_address.name!r} is not mapped")
        else:
            remote_file = self._remote_files.find_by_start_address(file_or_address)
            if remote_file is None:
                raise ValueError(f"no remote file mapped at address 0x{file_or_address:X}")

        if not self._is_connected:
            raise RuntimeError("cannot open remote file before handshake completes")
        remote_file.open()
        self._emit_command(OpenFileCmd(remote_file.address))
        return remote_file

    def close_remote_file(self, file_or_address: File | int) -> File:
        """Close an opened remote file and transmit ``CloseFileCmd``."""
        if isinstance(file_or_address, File):
            remote_file = self._remote_files.find_by_start_address(file_or_address.address)
            if remote_file is not file_or_address:
                raise ValueError(f"remote file {file_or_address.name!r} is not mapped")
        else:
            remote_file = self._remote_files.find_by_start_address(file_or_address)
            if remote_file is None:
                raise ValueError(f"no remote file mapped at address 0x{file_or_address:X}")

        remote_file.close()
        if self._is_connected:
            self._emit_command(CloseFileCmd(remote_file.address))
        return remote_file

    def write_local_file(
        self,
        file_or_address: File | int,
        offset: int,
        data: bytes | bytearray | memoryview,
    ) -> bool:
        """Transmit a write to an open local file, fragmenting if larger than ``max_chunk_size``.

        Returns:
            ``True`` if bytes were transmitted, ``False`` if the session is not
            connected or the file is not currently open by the remote peer.
        """
        if isinstance(file_or_address, File):
            local_file = self._local_files.find_by_start_address(file_or_address.address)
            if local_file is not file_or_address:
                raise ValueError(f"local file {file_or_address.name!r} is not mapped")
        else:
            local_file = self._local_files.find_by_start_address(file_or_address)
            if local_file is None:
                raise ValueError(f"no local file mapped at address 0x{file_or_address:X}")

        payload = bytes(data)
        if offset < 0 or offset + len(payload) > local_file.size:
            raise ValueError(
                f"write range [{offset}, {offset + len(payload)}) out of bounds "
                f"for file {local_file.name!r} (size={local_file.size})"
            )

        if not self._is_connected or not local_file.is_open:
            return False

        base_addr = local_file.address + offset
        total_len = len(payload)
        if total_len == 0:
            self._emit_bytes(encode_message(base_addr, b"", more_bit=False, header_size=self._header_size))
            return True

        pos = 0
        while pos < total_len:
            end_pos = min(pos + self._max_chunk_size, total_len)
            more_bit = end_pos < total_len
            chunk = payload[pos:end_pos]
            frame = encode_message(
                base_addr + pos,
                chunk,
                more_bit=more_bit,
                header_size=self._header_size,
            )
            self._emit_bytes(frame)
            pos = end_pos
        return True

    def send_nack(self, error_code: int, name: str = "") -> None:
        """Transmit an ``RMF_CMD_NACK`` command to the peer."""
        self._emit_command(NackCmd(error_code=error_code, name=name))

    def feed(self, data: bytes | bytearray | memoryview) -> int:
        """Feed raw incoming wire bytes into the state machine.

        Returns:
            The number of complete frames processed from this call.
        """
        if data:
            self._rx_stream.extend(data)

        frames_processed = 0
        offset = 0
        end = len(self._rx_stream)
        while offset < end:
            consumed, payload = decode_frame(
                self._rx_stream,
                offset=offset,
                end=end,
                header_size=self._header_size,
            )
            if consumed == 0 or payload is None:
                break
            offset += consumed
            frames_processed += 1
            self._process_frame(payload)

        if offset > 0:
            del self._rx_stream[:offset]
        return frames_processed

    def _process_frame(self, payload: bytes) -> None:
        """Decode and dispatch one framed RemoteFile binary message."""
        try:
            addr_header, body = decode_data_message(payload)
        except ValueError as exc:
            self._report_protocol_error(f"invalid binary message header: {exc}")
            return

        if addr_header.address == CMD_AREA_START_ADDRESS:
            if addr_header.more_bit:
                self._report_protocol_error("fragmented control-area command is not allowed")
                return
            if len(body) > CMD_AREA_SIZE:
                self._report_protocol_error(f"control-area write exceeds {CMD_AREA_SIZE} bytes")
                return
            self._process_command_bytes(body)
            return

        if addr_header.address > CMD_AREA_START_ADDRESS:
            self._report_protocol_error(
                f"illegal control-area write at non-base address 0x{addr_header.address:X}"
            )
            return

        self._process_data_write(addr_header.address, body, addr_header.more_bit)

    def _process_command_bytes(self, body: bytes) -> None:
        """Decode and handle a single control-area command."""
        try:
            cmd = decode_command(body)
        except ValueError as exc:
            self._report_protocol_error(f"invalid control command: {exc}")
            return

        if isinstance(cmd, AcceptHeaderCmd):
            self._handle_accept_header(cmd)
        elif isinstance(cmd, PublishFileCmd):
            self._handle_publish_file(cmd)
        elif isinstance(cmd, RevokeFileCmd):
            self._handle_revoke_file(cmd)
        elif isinstance(cmd, OpenFileCmd):
            self._handle_open_file(cmd)
        elif isinstance(cmd, CloseFileCmd):
            self._handle_close_file(cmd)
        elif isinstance(cmd, NackCmd):
            if self.on_nack is not None:
                self.on_nack(cmd.error_code, cmd.name)
        elif isinstance(cmd, HeartbeatRequestCmd):
            self._emit_command(HeartbeatResponseCmd())
        elif isinstance(cmd, PingRequestCmd):
            self._emit_command(PingResponseCmd(cmd.address, cmd.timestamp_sec, cmd.timestamp_msec))
        elif isinstance(cmd, (AckCmd, HeartbeatResponseCmd, PingResponseCmd)):
            pass

    def _handle_accept_header(self, cmd: AcceptHeaderCmd) -> None:
        """Complete the RMFP/1.1 handshake and publish registered local files."""
        self._connection_id = cmd.connection_id
        self._is_connected = True
        self.publish_local_files()
        if self.on_connected is not None:
            self.on_connected(cmd.connection_id)

    def _handle_publish_file(self, cmd: PublishFileCmd) -> None:
        """Map an announced remote file and notify listeners."""
        try:
            remote_file = self._remote_files.add(cmd.file_info)
        except ValueError as exc:
            self._report_protocol_error(f"failed to map remote file {cmd.file_info.name!r}: {exc}")
            return
        if self.on_remote_file_published is not None:
            self.on_remote_file_published(remote_file)

    def _handle_revoke_file(self, cmd: RevokeFileCmd) -> None:
        """Unmap a revoked remote file and notify listeners."""
        removed = self._remote_files.remove(cmd.address)
        if removed is None:
            self._report_protocol_error(f"revoke for unknown remote file at 0x{cmd.address:X}")
            return
        removed.notify_revoke()
        if self.on_remote_file_revoked is not None:
            self.on_remote_file_revoked(removed)

    def _handle_open_file(self, cmd: OpenFileCmd) -> None:
        """Handle a remote request to open one of our local files."""
        local_file = self._local_files.find_by_start_address(cmd.address)
        if local_file is None:
            self._report_protocol_error(f"open request for unknown local file at 0x{cmd.address:X}")
            return
        local_file.open()

    def _handle_close_file(self, cmd: CloseFileCmd) -> None:
        """Handle a remote request to close one of our local files."""
        local_file = self._local_files.find_by_start_address(cmd.address)
        if local_file is None:
            self._report_protocol_error(f"close request for unknown local file at 0x{cmd.address:X}")
            return
        local_file.close()

    def _process_data_write(self, address: int, body: bytes, more_bit: bool) -> None:
        """Reassemble and dispatch a remote write targeting a mapped remote file."""
        try:
            assembled = self._rx_fragments.write(address, body, more_bit)
        except ValueError as exc:
            self._report_protocol_error(str(exc))
            return

        if assembled is None:
            return

        start_addr, full_data = assembled
        remote_file = self._remote_files.find_by_address(start_addr)
        if remote_file is None:
            self._report_protocol_error(f"write to unmapped remote address 0x{start_addr:X}")
            return
        if not remote_file.is_open:
            self._report_protocol_error(f"write to unopened remote file {remote_file.name!r}")
            return
        if not remote_file.address_in_range(start_addr, len(full_data)):
            self._report_protocol_error(
                f"write at 0x{start_addr:X} ({len(full_data)} bytes) exceeds bounds of {remote_file.name!r}"
            )
            return

        offset = start_addr - remote_file.address
        remote_file.notify_write(offset, full_data)
