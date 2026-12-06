"""RemoteFile virtual memory map and address allocator."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import replace
from typing import Iterator

from apx.remotefile.file import ApxFileType, File, infer_apx_file_type
from apx.remotefile.protocol import (
    CMD_AREA_START_ADDRESS,
    INVALID_ADDRESS,
    PORT_COUNT_AREA_START_ADDRESS,
    FileInfo,
)

# Default allocation regions & alignments (matching c-apx and APX virtual memory map)
PORT_DATA_ADDRESS_START = 0x00000000
PORT_DATA_ADDRESS_ALIGNMENT = 0x00000400  # 1 KB

DEFINITION_ADDRESS_START = 0x04000000  # 64 MB
DEFINITION_ADDRESS_ALIGNMENT = 0x00040000  # 256 KB

PORT_COUNT_ADDRESS_START = PORT_COUNT_AREA_START_ADDRESS  # 0x08000000 (128 MB)
PORT_COUNT_ADDRESS_ALIGNMENT = 0x00000400  # 1 KB

USER_DEFINED_ADDRESS_START = 0x20000000  # 512 MB
USER_DEFINED_ADDRESS_ALIGNMENT = 0x00001000  # 4 KB

_REGION_CONFIG: dict[ApxFileType, tuple[int, int, int]] = {
    # ApxFileType -> (region_start, region_end, alignment)
    ApxFileType.PROVIDE_PORT_DATA: (PORT_DATA_ADDRESS_START, DEFINITION_ADDRESS_START, PORT_DATA_ADDRESS_ALIGNMENT),
    ApxFileType.REQUIRE_PORT_DATA: (PORT_DATA_ADDRESS_START, DEFINITION_ADDRESS_START, PORT_DATA_ADDRESS_ALIGNMENT),
    ApxFileType.DEFINITION: (DEFINITION_ADDRESS_START, PORT_COUNT_ADDRESS_START, DEFINITION_ADDRESS_ALIGNMENT),
    ApxFileType.PROVIDE_PORT_COUNT: (
        PORT_COUNT_ADDRESS_START, USER_DEFINED_ADDRESS_START, PORT_COUNT_ADDRESS_ALIGNMENT
    ),
    ApxFileType.REQUIRE_PORT_COUNT: (
        PORT_COUNT_ADDRESS_START, USER_DEFINED_ADDRESS_START, PORT_COUNT_ADDRESS_ALIGNMENT
    ),
    ApxFileType.UNKNOWN: (USER_DEFINED_ADDRESS_START, CMD_AREA_START_ADDRESS, USER_DEFINED_ADDRESS_ALIGNMENT),
}


def _align_up(address: int, alignment: int) -> int:
    """Round ``address`` up to the next multiple of power-of-two ``alignment``."""
    return (address + alignment - 1) & ~(alignment - 1)


class FileMap:
    """Maintains a non-overlapping, address-sorted set of virtual files."""

    def __init__(self, is_remote: bool = False) -> None:
        self._is_remote = is_remote
        self._files: list[File] = []
        self._addresses: list[int] = []
        self._by_name: dict[str, File] = {}

    @property
    def is_remote(self) -> bool:
        """Return True if this map tracks remote peer files."""
        return self._is_remote

    @property
    def files(self) -> tuple[File, ...]:
        """Return a snapshot tuple of mapped files sorted by start address."""
        return tuple(self._files)

    def __len__(self) -> int:
        return len(self._files)

    def __iter__(self) -> Iterator[File]:
        return iter(self._files)

    def _auto_assign_address(self, name: str, size: int) -> int:
        """Choose the next aligned, non-overlapping address in the file's region."""
        apx_type = infer_apx_file_type(name)
        region_start, region_end, alignment = _REGION_CONFIG[apx_type]
        candidate = region_start

        for existing in self._files:
            if existing.address < region_start:
                continue
            if existing.address >= region_end:
                break
            if existing.end_address > candidate:
                candidate = _align_up(existing.end_address, alignment)

        if candidate >= CMD_AREA_START_ADDRESS or size > CMD_AREA_START_ADDRESS - candidate:
            raise ValueError(f"no available address space for file {name!r} (size={size})")
        if candidate + size > region_end:
            raise ValueError(f"file {name!r} (size={size}) exceeds its memory region ending at 0x{region_end:X}")
        return candidate

    def _find_insert_index(self, address: int, size: int) -> int:
        """Return the sorted insertion index, raising ValueError if overlapping."""
        end_address = address + size
        if address < 0 or address >= CMD_AREA_START_ADDRESS or end_address > CMD_AREA_START_ADDRESS:
            raise ValueError(f"file address range [0x{address:X}, 0x{end_address:X}) is out of bounds")

        idx = bisect_right(self._addresses, address)
        if idx > 0:
            prev_file = self._files[idx - 1]
            if prev_file.address == address or prev_file.end_address > address:
                raise ValueError(
                    f"address range [0x{address:X}, 0x{end_address:X}) overlaps existing file {prev_file.name!r}"
                )
        if idx < len(self._files):
            next_file = self._files[idx]
            if end_address > next_file.address:
                raise ValueError(
                    f"address range [0x{address:X}, 0x{end_address:X}) overlaps existing file {next_file.name!r}"
                )
        return idx

    def add(self, file_info: FileInfo) -> File:
        """Create and register a File in this map, auto-assigning address if unset."""
        if file_info.name in self._by_name:
            raise ValueError(f"file {file_info.name!r} already exists in FileMap")

        if file_info.address == INVALID_ADDRESS:
            assigned_addr = self._auto_assign_address(file_info.name, file_info.size)
            resolved_info = replace(file_info, address=assigned_addr)
        else:
            resolved_info = file_info

        insert_idx = self._find_insert_index(resolved_info.address, resolved_info.size)
        file_obj = File(resolved_info, is_remote=self._is_remote)
        self._files.insert(insert_idx, file_obj)
        self._addresses.insert(insert_idx, resolved_info.address)
        self._by_name[resolved_info.name] = file_obj
        return file_obj

    def remove(self, file_or_address: File | int) -> File | None:
        """Remove a file by File object or start address, returning it if found."""
        if isinstance(file_or_address, File):
            target_addr = file_or_address.address
        else:
            target_addr = file_or_address

        idx = bisect_right(self._addresses, target_addr) - 1
        if idx < 0 or self._addresses[idx] != target_addr:
            return None
        file_obj = self._files[idx]
        if isinstance(file_or_address, File) and file_obj is not file_or_address:
            return None
        del self._files[idx]
        del self._addresses[idx]
        self._by_name.pop(file_obj.name, None)
        return file_obj

    def find_by_address(self, address: int) -> File | None:
        """Find the file whose ``[address, end_address)`` range contains ``address``."""
        idx = bisect_right(self._addresses, address) - 1
        if idx < 0:
            return None
        candidate = self._files[idx]
        if candidate.size == 0:
            return candidate if address == candidate.address else None
        if candidate.address <= address < candidate.end_address:
            return candidate
        return None

    def find_by_start_address(self, address: int) -> File | None:
        """Find the file with exact start address ``address``."""
        idx = bisect_right(self._addresses, address) - 1
        if idx >= 0 and self._addresses[idx] == address:
            return self._files[idx]
        return None

    def find_by_name(self, name: str) -> File | None:
        """Find a mapped file by its exact name."""
        return self._by_name.get(name)

    def clear(self) -> None:
        """Remove all files from this map."""
        self._files.clear()
        self._addresses.clear()
        self._by_name.clear()
