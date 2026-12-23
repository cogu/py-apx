"""Abstract transport connection interface for APX clients."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Callable


class Connection(ABC):
    """Abstract byte-stream connection shared by socket transports and TestConnection."""

    @property
    @abstractmethod
    def is_connected(self) -> bool:
        """Return True if the underlying transport is currently connected."""

    @abstractmethod
    def send(self, data: bytes) -> None:
        """Transmit raw wire bytes to the remote peer."""

    @abstractmethod
    def set_connect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register a callback invoked when the transport connects or reconnects."""

    @abstractmethod
    def set_receive_handler(self, handler: Callable[[bytes], Any] | None) -> None:
        """Register a callback invoked whenever raw bytes arrive from the peer."""

    @abstractmethod
    def set_disconnect_handler(self, handler: Callable[[], None] | None) -> None:
        """Register a callback invoked when the transport disconnects."""

    @abstractmethod
    def close(self) -> None:
        """Close the transport connection cleanly."""
