"""Manages attached APX NodeInstances and routes RemoteFile events to them."""
from __future__ import annotations

from typing import Any, Callable, Iterator

import apx.base as apx_base
import apx.model as apx_model
from apx.parser.node import NodeParser
from apx.remotefile.file import File
from apx.remotefile.file_manager import FileManager
from apx.runtime.node_instance import NodeInstance, PortInstance


def _split_node_name(filename: str) -> str | None:
    """Extract the node name stem from an APX virtual filename."""
    dot_idx = filename.rfind(".")
    if dot_idx <= 0:
        return None
    return filename[:dot_idx]


class NodeManager:
    """Tracks one or more live NodeInstances attached to a FileManager."""

    def __init__(self, file_manager: FileManager | None = None) -> None:
        self._nodes: list[NodeInstance] = []
        self._nodes_by_name: dict[str, NodeInstance] = {}
        self._file_manager: FileManager | None = None

        self.on_require_port_data: Callable[[NodeInstance, PortInstance, Any], None] | None = None
        self.on_port_count_changed: Callable[[NodeInstance, PortInstance, int], None] | None = None

        if file_manager is not None:
            self.attach_file_manager(file_manager)

    @property
    def nodes(self) -> tuple[NodeInstance, ...]:
        """Return a snapshot tuple of attached NodeInstances."""
        return tuple(self._nodes)

    @property
    def last_attached_node(self) -> NodeInstance | None:
        """Return the most recently attached NodeInstance, or None if empty."""
        return self._nodes[-1] if self._nodes else None

    def __len__(self) -> int:
        return len(self._nodes)

    def __iter__(self) -> Iterator[NodeInstance]:
        return iter(self._nodes)

    def attach_file_manager(self, file_manager: FileManager) -> None:
        """Bind this NodeManager and all currently attached nodes to ``file_manager``."""
        self._file_manager = file_manager
        file_manager.on_remote_file_published = self._handle_remote_file_published
        for node_instance in self._nodes:
            node_instance.attach_to_file_manager(file_manager)

    def attach_node(self, node: apx_model.Node | apx_base.Node | NodeInstance) -> NodeInstance:
        """Attach a Node or NodeInstance, registering its virtual files if a FileManager is attached."""
        node_instance = node if isinstance(node, NodeInstance) else NodeInstance(node)
        if node_instance.name in self._nodes_by_name:
            raise ValueError(f"node '{node_instance.name}' is already attached")

        node_instance.on_require_port_written = (
            lambda port, value, ni=node_instance: self._dispatch_require_port_data(ni, port, value)
        )
        node_instance.on_port_count_changed = (
            lambda port, count, ni=node_instance: self._dispatch_port_count_changed(ni, port, count)
        )

        self._nodes.append(node_instance)
        self._nodes_by_name[node_instance.name] = node_instance

        if self._file_manager is not None:
            node_instance.attach_to_file_manager(self._file_manager)
        return node_instance

    def build_node(self, apx_text: str, *, auto_upgrade: bool = False) -> NodeInstance:
        """Parse an APX/1.3 IDL text string and attach the resulting node."""
        model_node = NodeParser().loads(apx_text, auto_upgrade=auto_upgrade)
        return self.attach_node(model_node)

    def find_node(self, name: str) -> NodeInstance | None:
        """Look up an attached NodeInstance by name."""
        return self._nodes_by_name.get(name)

    def find_port(self, node_name: str, port_name: str) -> PortInstance | None:
        """Look up a PortInstance by node name and port name."""
        node_instance = self._nodes_by_name.get(node_name)
        if node_instance is None:
            return None
        return node_instance.find_port(port_name)

    def reset_connection_counts(self) -> None:
        """Reset `.cin`/`.cout` counts to 0 across all attached nodes."""
        for node_instance in self._nodes:
            node_instance.reset_connection_counts()

    def _handle_remote_file_published(self, file_obj: File) -> None:
        """Route a server-published remote file to the matching NodeInstance."""
        node_name = _split_node_name(file_obj.name)
        if node_name is None:
            return
        node_instance = self._nodes_by_name.get(node_name)
        if node_instance is not None:
            node_instance.handle_remote_file_published(file_obj)

    def _dispatch_require_port_data(
        self,
        node_instance: NodeInstance,
        port_instance: PortInstance,
        value: Any,
    ) -> None:
        """Forward a require-port update to the manager-level listener."""
        if self.on_require_port_data is not None:
            self.on_require_port_data(node_instance, port_instance, value)

    def _dispatch_port_count_changed(
        self,
        node_instance: NodeInstance,
        port_instance: PortInstance,
        count: int,
    ) -> None:
        """Forward a port connection count change to the manager-level listener."""
        if self.on_port_count_changed is not None:
            self.on_port_count_changed(node_instance, port_instance, count)
