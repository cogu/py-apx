"""Thread-safe runtime data buffers and VM pack/unpack helpers for an APX node."""
from __future__ import annotations

import struct
import threading
from typing import Any, Protocol

import apx.base as apx_base
from apx.exception import ValueRangeError, ValueTypeError
from apx.vm.machine import VirtualMachine

_ST_U16_LE = struct.Struct("<H")
PORT_COUNT_ENTRY_SIZE = 2


class CompiledPortProtocol(Protocol):
    """Minimal protocol for a compiled port descriptor consumed by NodeData."""

    @property
    def port_id(self) -> int:
        """Zero-based port index within its direction."""

    @property
    def name(self) -> str:
        """Port name."""

    @property
    def is_provide(self) -> bool:
        """True for provide ports, False for require ports."""

    @property
    def data_offset(self) -> int:
        """Byte offset in `.out` or `.in` buffer."""

    @property
    def data_size(self) -> int:
        """Encoded byte size in `.out` or `.in` buffer."""

    @property
    def pack_program(self) -> bytes:
        """Compiled APX VM 2.1 pack program."""

    @property
    def unpack_program(self) -> bytes:
        """Compiled APX VM 2.1 unpack program."""


def _raise_for_vm_error(action: str, port_name: str, result: apx_base.Result) -> None:
    """Translate a non-NO_ERROR VM result code into a Python exception."""
    if result == apx_base.Result.VALUE_TYPE_ERROR:
        raise ValueTypeError(f"failed to {action} port '{port_name}': {result.name}")
    if result == apx_base.Result.VALUE_RANGE_ERROR:
        raise ValueRangeError(f"failed to {action} port '{port_name}': {result.name}")
    raise ValueError(f"failed to {action} port '{port_name}': {result.name}")


class NodeData:
    """Owns the `.apx`, `.out`, `.in`, `.cout`, and `.cin` buffers of a live node."""

    def __init__(
        self,
        definition_bytes: bytes,
        out_size: int,
        in_size: int,
        num_provide_ports: int,
        num_require_ports: int,
    ) -> None:
        self._lock = threading.RLock()
        self._vm = VirtualMachine()
        self._definition_bytes = bytes(definition_bytes)
        self._out_buffer = bytearray(out_size)
        self._in_buffer = bytearray(in_size)
        self._cout_buffer = bytearray(num_provide_ports * PORT_COUNT_ENTRY_SIZE)
        self._cin_buffer = bytearray(num_require_ports * PORT_COUNT_ENTRY_SIZE)
        self._num_provide_ports = num_provide_ports
        self._num_require_ports = num_require_ports

    @property
    def definition_bytes(self) -> bytes:
        """Return serialized APX/1.3 definition UTF-8 bytes."""
        return self._definition_bytes

    @property
    def out_size(self) -> int:
        """Return `.out` buffer size in bytes."""
        return len(self._out_buffer)

    @property
    def in_size(self) -> int:
        """Return `.in` buffer size in bytes."""
        return len(self._in_buffer)

    @property
    def cout_size(self) -> int:
        """Return `.cout` buffer size in bytes."""
        return len(self._cout_buffer)

    @property
    def cin_size(self) -> int:
        """Return `.cin` buffer size in bytes."""
        return len(self._cin_buffer)

    def _pack_into_bytes(self, port: CompiledPortProtocol, value: Any) -> bytes:
        """Pack a Python value into a newly allocated byte buffer using the VM."""
        scratch = bytearray(port.data_size)
        rc = self._vm.select_program(port.pack_program)
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("select pack program for", port.name, rc)
        rc = self._vm.set_write_buffer(scratch)
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("prepare write buffer for", port.name, rc)
        rc = self._vm.pack_value(value)
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("pack", port.name, rc)
        return bytes(scratch)

    def _unpack_from_slice(self, port: CompiledPortProtocol, raw: bytes) -> Any:
        """Unpack a Python value from raw port bytes using the VM."""
        rc = self._vm.select_program(port.unpack_program)
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("select unpack program for", port.name, rc)
        rc = self._vm.set_read_buffer(raw)
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("prepare read buffer for", port.name, rc)
        rc = self._vm.unpack_value()
        if rc != apx_base.NO_ERROR:
            _raise_for_vm_error("unpack", port.name, rc)
        return self._vm.value()

    def write_provide_port(self, port: CompiledPortProtocol, value: Any) -> bytes:
        """Pack ``value`` into `.out` for ``port`` and return the packed bytes."""
        if not port.is_provide:
            raise ValueError(f"cannot write provide data to require port '{port.name}'")
        with self._lock:
            packed = self._pack_into_bytes(port, value)
            end = port.data_offset + port.data_size
            self._out_buffer[port.data_offset:end] = packed
            return packed

    def init_require_port(self, port: CompiledPortProtocol, value: Any) -> bytes:
        """Pack an initial value into `.in` for ``port`` before server data arrives."""
        if port.is_provide:
            raise ValueError(f"cannot initialize require data on provide port '{port.name}'")
        with self._lock:
            packed = self._pack_into_bytes(port, value)
            end = port.data_offset + port.data_size
            self._in_buffer[port.data_offset:end] = packed
            return packed

    def read_port(self, port: CompiledPortProtocol) -> Any:
        """Read and unpack the current value of a provide or require port."""
        with self._lock:
            buf = self._out_buffer if port.is_provide else self._in_buffer
            raw = bytes(buf[port.data_offset:port.data_offset + port.data_size])
            return self._unpack_from_slice(port, raw)

    def read_out_snapshot(self) -> bytes:
        """Return a thread-safe copy of the entire `.out` buffer."""
        with self._lock:
            return bytes(self._out_buffer)

    def read_in_snapshot(self) -> bytes:
        """Return a thread-safe copy of the entire `.in` buffer."""
        with self._lock:
            return bytes(self._in_buffer)

    def write_in_data(self, offset: int, data: bytes | bytearray) -> None:
        """Write raw bytes received from `<Node>.in` into the `.in` buffer."""
        end = offset + len(data)
        if offset < 0 or end > len(self._in_buffer):
            raise ValueError(
                f"write range [{offset}, {end}) out of bounds for .in buffer (size={len(self._in_buffer)})"
            )
        with self._lock:
            self._in_buffer[offset:end] = data

    def _update_count_buffer(
        self,
        buf: bytearray,
        num_ports: int,
        offset: int,
        data: bytes | bytearray,
    ) -> list[tuple[int, int]]:
        """Apply a `.cout` or `.cin` write and return ``(port_id, new_count)`` for changed ports."""
        end = offset + len(data)
        if offset < 0 or end > len(buf):
            raise ValueError(f"write range [{offset}, {end}) out of bounds for count buffer (size={len(buf)})")
        if not data:
            return []

        first_port = offset // PORT_COUNT_ENTRY_SIZE
        last_port = min((end - 1) // PORT_COUNT_ENTRY_SIZE, num_ports - 1)
        changes: list[tuple[int, int]] = []
        with self._lock:
            old_counts = [
                _ST_U16_LE.unpack_from(buf, pid * PORT_COUNT_ENTRY_SIZE)[0]
                for pid in range(first_port, last_port + 1)
            ]
            buf[offset:end] = data
            for idx, pid in enumerate(range(first_port, last_port + 1)):
                new_count = _ST_U16_LE.unpack_from(buf, pid * PORT_COUNT_ENTRY_SIZE)[0]
                if new_count != old_counts[idx]:
                    changes.append((pid, new_count))
        return changes

    def update_cout_data(self, offset: int, data: bytes | bytearray) -> list[tuple[int, int]]:
        """Update `.cout` buffer and return ``(provide_port_id, new_count)`` for changed counts."""
        return self._update_count_buffer(self._cout_buffer, self._num_provide_ports, offset, data)

    def update_cin_data(self, offset: int, data: bytes | bytearray) -> list[tuple[int, int]]:
        """Update `.cin` buffer and return ``(require_port_id, new_count)`` for changed counts."""
        return self._update_count_buffer(self._cin_buffer, self._num_require_ports, offset, data)

    def _reset_count_buffer(self, buf: bytearray, num_ports: int) -> list[tuple[int, int]]:
        """Reset all non-zero port counts in ``buf`` to 0 and return changed entries."""
        changes: list[tuple[int, int]] = []
        with self._lock:
            for pid in range(num_ports):
                byte_off = pid * PORT_COUNT_ENTRY_SIZE
                old_count = _ST_U16_LE.unpack_from(buf, byte_off)[0]
                if old_count != 0:
                    _ST_U16_LE.pack_into(buf, byte_off, 0)
                    changes.append((pid, 0))
        return changes

    def reset_cout_counts(self) -> list[tuple[int, int]]:
        """Reset all provide-port counts to 0 and return ``(port_id, 0)`` for changed ports."""
        return self._reset_count_buffer(self._cout_buffer, self._num_provide_ports)

    def reset_cin_counts(self) -> list[tuple[int, int]]:
        """Reset all require-port counts to 0 and return ``(port_id, 0)`` for changed ports."""
        return self._reset_count_buffer(self._cin_buffer, self._num_require_ports)

    def get_provide_port_count(self, port_id: int) -> int:
        """Return the current consumer count for provide port ``port_id``."""
        if port_id < 0 or port_id >= self._num_provide_ports:
            raise IndexError(f"provide port_id out of range: {port_id}")
        with self._lock:
            return _ST_U16_LE.unpack_from(self._cout_buffer, port_id * PORT_COUNT_ENTRY_SIZE)[0]

    def get_require_port_count(self, port_id: int) -> int:
        """Return the current provider count for require port ``port_id``."""
        if port_id < 0 or port_id >= self._num_require_ports:
            raise IndexError(f"require port_id out of range: {port_id}")
        with self._lock:
            return _ST_U16_LE.unpack_from(self._cin_buffer, port_id * PORT_COUNT_ENTRY_SIZE)[0]
