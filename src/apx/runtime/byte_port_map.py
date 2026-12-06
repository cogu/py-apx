"""Byte offset to port ID lookup map for packed APX port buffers."""
from __future__ import annotations

from bisect import bisect_right
from typing import Sequence


class BytePortMap:
    """Maps byte offsets and byte ranges in `.out`/`.in` buffers to integer port IDs."""

    def __init__(self, port_sizes: Sequence[int]) -> None:
        self._offsets: list[int] = []
        self._sizes: list[int] = []
        offset = 0
        for size in port_sizes:
            if size < 0:
                raise ValueError(f"port size must be non-negative (got {size})")
            self._offsets.append(offset)
            self._sizes.append(size)
            offset += size
        self._total_size = offset

    @property
    def total_size(self) -> int:
        """Return total packed buffer size in bytes."""
        return self._total_size

    @property
    def num_ports(self) -> int:
        """Return number of ports indexed by this map."""
        return len(self._sizes)

    def offset_of(self, port_id: int) -> int:
        """Return the starting byte offset of ``port_id``."""
        return self._offsets[port_id]

    def size_of(self, port_id: int) -> int:
        """Return the encoded byte size of ``port_id``."""
        return self._sizes[port_id]

    def lookup(self, offset: int) -> int | None:
        """Return the port ID owning byte ``offset``, or ``None`` if out of range."""
        if offset < 0 or offset >= self._total_size or not self._offsets:
            return None
        idx = bisect_right(self._offsets, offset) - 1
        if idx < 0:
            return None
        if self._offsets[idx] <= offset < self._offsets[idx] + self._sizes[idx]:
            return idx
        return None

    def lookup_range(self, offset: int, size: int) -> list[int]:
        """Return ordered port IDs overlapping the byte range ``[offset, offset + size)``."""
        if size <= 0 or offset < 0 or offset >= self._total_size or not self._offsets:
            return []
        end = min(offset + size, self._total_size)
        first_idx = max(bisect_right(self._offsets, offset) - 1, 0)

        port_ids: list[int] = []
        idx = first_idx
        num_ports = len(self._offsets)
        while idx < num_ports and self._offsets[idx] < end:
            port_end = self._offsets[idx] + self._sizes[idx]
            if port_end > offset:
                port_ids.append(idx)
            idx += 1
        return port_ids
