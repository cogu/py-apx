"""RemoteFile virtual file representation."""
from __future__ import annotations

from enum import IntEnum
from typing import Callable

from apx.remotefile.protocol import DigestType, FileInfo, FileType


class ApxFileType(IntEnum):
    """APX-level virtual file role inferred from the file name suffix."""

    UNKNOWN = 0
    DEFINITION = 1
    PROVIDE_PORT_DATA = 2
    REQUIRE_PORT_DATA = 3
    PROVIDE_PORT_COUNT = 4
    REQUIRE_PORT_COUNT = 5


def infer_apx_file_type(name: str) -> ApxFileType:
    """Infer the APX virtual file role from its filename extension."""
    if name.endswith(".apx"):
        return ApxFileType.DEFINITION
    if name.endswith(".out"):
        return ApxFileType.PROVIDE_PORT_DATA
    if name.endswith(".in"):
        return ApxFileType.REQUIRE_PORT_DATA
    if name.endswith(".cout"):
        return ApxFileType.PROVIDE_PORT_COUNT
    if name.endswith(".cin"):
        return ApxFileType.REQUIRE_PORT_COUNT
    return ApxFileType.UNKNOWN


class File:
    """Represents a local or remote virtual file mapped in a FileMap."""

    def __init__(self, file_info: FileInfo, is_remote: bool = False) -> None:
        self._file_info = file_info
        self._is_remote = is_remote
        self._is_open = False
        self._apx_file_type = infer_apx_file_type(file_info.name)
        self.on_open: Callable[[File], None] | None = None
        self.on_close: Callable[[File], None] | None = None
        self.on_write: Callable[[File, int, bytes], None] | None = None
        self.on_revoke: Callable[[File], None] | None = None

    @property
    def file_info(self) -> FileInfo:
        """Return the immutable FileInfo descriptor."""
        return self._file_info

    @property
    def name(self) -> str:
        """Return the virtual file name."""
        return self._file_info.name

    @property
    def address(self) -> int:
        """Return the file start address in its memory map."""
        return self._file_info.address

    @property
    def size(self) -> int:
        """Return the file size in bytes."""
        return self._file_info.size

    @property
    def end_address(self) -> int:
        """Return the exclusive end address (``address + size``)."""
        return self._file_info.address + self._file_info.size

    @property
    def file_type(self) -> FileType:
        """Return the RemoteFile wire FileType."""
        return self._file_info.file_type

    @property
    def apx_file_type(self) -> ApxFileType:
        """Return the inferred APX file role."""
        return self._apx_file_type

    @property
    def digest_type(self) -> DigestType:
        """Return the digest algorithm identifier."""
        return self._file_info.digest_type

    @property
    def digest_data(self) -> bytes:
        """Return the digest bytes (empty if DigestType.NONE)."""
        return self._file_info.digest_data

    @property
    def is_remote(self) -> bool:
        """Return True if this file is owned by the remote peer."""
        return self._is_remote

    @property
    def is_open(self) -> bool:
        """Return True if this file is currently open."""
        return self._is_open

    def address_in_range(self, address: int, size: int = 1) -> bool:
        """Return True if ``[address, address + size)`` lies within this file."""
        if size < 0 or address < self.address:
            return False
        if size == 0:
            return address <= self.end_address
        return address + size <= self.end_address

    def open(self) -> None:
        """Mark the file as open and invoke ``on_open`` if newly opened."""
        if not self._is_open:
            self._is_open = True
            if self.on_open is not None:
                self.on_open(self)

    def close(self) -> None:
        """Mark the file as closed and invoke ``on_close`` if previously open."""
        if self._is_open:
            self._is_open = False
            if self.on_close is not None:
                self.on_close(self)

    def notify_write(self, offset: int, data: bytes) -> None:
        """Dispatch a completed remote write to the registered ``on_write`` handler."""
        if self.on_write is not None:
            self.on_write(self, offset, data)

    def notify_revoke(self) -> None:
        """Close the file if open and invoke ``on_revoke`` if registered."""
        self.close()
        if self.on_revoke is not None:
            self.on_revoke(self)

    def __repr__(self) -> str:
        side = "remote" if self._is_remote else "local"
        state = "open" if self._is_open else "closed"
        return (
            f"File(name={self.name!r}, address=0x{self.address:X}, "
            f"size={self.size}, {side}, {state})"
        )
