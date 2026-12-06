"""Live APX NodeInstance and PortInstance bound to RemoteFile virtual files."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import apx.base as apx_base
import apx.model as apx_model
from apx.parser.node import NodeParser
from apx.remotefile.file import ApxFileType, File
from apx.remotefile.file_manager import FileManager
from apx.remotefile.protocol import FileInfo
from apx.runtime.byte_port_map import BytePortMap
from apx.runtime.node_data import PORT_COUNT_ENTRY_SIZE, NodeData
from apx.vm.base import ProgramType
from apx.vm.compiler import Compiler
from apx.vm.program import Decoder
from apx.writer import Writer


@dataclass(frozen=True)
class PortInstance:
    """Compiled runtime handle for a single provide or require port."""

    port_id: int
    port_type: apx_base.PortType
    name: str
    data_offset: int
    data_size: int
    pack_program: bytes
    unpack_program: bytes
    model_port: apx_model.Port
    is_dynamic: bool = False
    is_queued: bool = False

    @property
    def is_provide(self) -> bool:
        """Return True if this is a provide port."""
        return self.port_type == apx_base.PortType.PROVIDE

    @property
    def is_require(self) -> bool:
        """Return True if this is a require port."""
        return self.port_type == apx_base.PortType.REQUIRE

    @property
    def count_offset(self) -> int:
        """Return this port's byte offset in `.cout` or `.cin`."""
        return self.port_id * PORT_COUNT_ENTRY_SIZE


def _prepare_model_node(node: apx_model.Node | apx_base.Node) -> apx_model.Node:
    """Convert and finalize a base or model Node into a finalized model Node."""
    if isinstance(node, apx_base.Node):
        return NodeParser().from_base_node(node)
    if isinstance(node, apx_model.Node):
        if not node.is_finalized:
            result = node.finalize()
            if result != apx_base.NO_ERROR:
                raise ValueError(f"failed to finalize node '{node.name}': {result.name}")
        return node
    raise TypeError(f"expected apx.model.Node or apx.base.Node, got {type(node).__name__}")


def _compile_port_list(ports: list[apx_model.Port]) -> tuple[tuple[PortInstance, ...], BytePortMap]:
    """Compile pack/unpack programs and byte offsets for a list of ports."""
    instances: list[PortInstance] = []
    sizes: list[int] = []
    decoder = Decoder()
    offset = 0

    for port_id, model_port in enumerate(ports):
        rc_pack, pack_prog = Compiler().compile_port(model_port, ProgramType.PACK)
        if rc_pack != apx_base.NO_ERROR or pack_prog is None:
            raise ValueError(f"failed to compile pack program for port '{model_port.name}': {rc_pack.name}")

        rc_unpack, unpack_prog = Compiler().compile_port(model_port, ProgramType.UNPACK)
        if rc_unpack != apx_base.NO_ERROR or unpack_prog is None:
            raise ValueError(f"failed to compile unpack program for port '{model_port.name}': {rc_unpack.name}")

        rc_sel = decoder.select_program(pack_prog)
        if rc_sel != apx_base.NO_ERROR:
            raise ValueError(f"failed to inspect compiled program for port '{model_port.name}': {rc_sel.name}")
        rc_hdr, header = decoder.parse_program_header()
        if rc_hdr != apx_base.NO_ERROR or header is None:
            raise ValueError(f"failed to parse program header for port '{model_port.name}': {rc_hdr.name}")

        data_size = header.data_size
        instances.append(
            PortInstance(
                port_id=port_id,
                port_type=model_port.port_type,
                name=model_port.name,
                data_offset=offset,
                data_size=data_size,
                pack_program=pack_prog,
                unpack_program=unpack_prog,
                model_port=model_port,
                is_dynamic=header.is_dynamic,
                is_queued=header.is_queued,
            )
        )
        sizes.append(data_size)
        offset += data_size

    return tuple(instances), BytePortMap(sizes)


class NodeInstance:
    """Live runtime instance of an APX node with `.apx`/`.out`/`.in`/`.cout`/`.cin` synchronization."""

    def __init__(self, node: apx_model.Node | apx_base.Node) -> None:
        self._model_node = _prepare_model_node(node)
        self._provide_ports, self._provide_byte_map = _compile_port_list(list(self._model_node.provide_ports))
        self._require_ports, self._require_byte_map = _compile_port_list(list(self._model_node.require_ports))

        self._provide_by_name: dict[str, PortInstance] = {p.name: p for p in self._provide_ports}
        self._require_by_name: dict[str, PortInstance] = {p.name: p for p in self._require_ports}
        self._ports_by_name: dict[str, PortInstance] = {**self._provide_by_name, **self._require_by_name}

        # Serialize canonical APX/1.3 definition matching the exact finalized port order
        apx_text = Writer(version="APX/1.3").write_str(self._model_node)
        if not apx_text.endswith("\n"):
            apx_text += "\n"
        definition_bytes = apx_text.encode("utf-8")

        self._node_data = NodeData(
            definition_bytes=definition_bytes,
            out_size=self._provide_byte_map.total_size,
            in_size=self._require_byte_map.total_size,
            num_provide_ports=len(self._provide_ports),
            num_require_ports=len(self._require_ports),
        )
        self._initialize_port_buffers()

        self._file_manager: FileManager | None = None
        self._definition_file: File | None = None
        self._out_file: File | None = None
        self._in_file: File | None = None
        self._cout_file: File | None = None
        self._cin_file: File | None = None

        # Runtime notification callbacks
        self.on_require_port_written: Callable[[PortInstance, Any], None] | None = None
        self.on_port_count_changed: Callable[[PortInstance, int], None] | None = None

    def _initialize_port_buffers(self) -> None:
        """Populate `.out` and `.in` buffers with declared port initial values."""
        for port in self._provide_ports:
            init_val = port.model_port.proper_init_value
            if init_val is not None:
                self._node_data.write_provide_port(port, init_val)
        for port in self._require_ports:
            init_val = port.model_port.proper_init_value
            if init_val is not None:
                self._node_data.init_require_port(port, init_val)

    @property
    def name(self) -> str:
        """Return the node name."""
        return self._model_node.name

    @property
    def model_node(self) -> apx_model.Node:
        """Return the finalized semantic model Node."""
        return self._model_node

    @property
    def node_data(self) -> NodeData:
        """Return the backing NodeData buffer manager."""
        return self._node_data

    @property
    def provide_ports(self) -> tuple[PortInstance, ...]:
        """Return all compiled provide ports indexed by port_id."""
        return self._provide_ports

    @property
    def require_ports(self) -> tuple[PortInstance, ...]:
        """Return all compiled require ports indexed by port_id."""
        return self._require_ports

    @property
    def provide_byte_map(self) -> BytePortMap:
        """Return the BytePortMap for `.out`."""
        return self._provide_byte_map

    @property
    def require_byte_map(self) -> BytePortMap:
        """Return the BytePortMap for `.in`."""
        return self._require_byte_map

    @property
    def definition_file(self) -> File | None:
        """Return the local `<Node>.apx` File once attached."""
        return self._definition_file

    @property
    def out_file(self) -> File | None:
        """Return the local `<Node>.out` File if provide ports exist and node is attached."""
        return self._out_file

    @property
    def in_file(self) -> File | None:
        """Return the remote `<Node>.in` File once published by the server."""
        return self._in_file

    @property
    def cout_file(self) -> File | None:
        """Return the remote `<Node>.cout` File once published by the server."""
        return self._cout_file

    @property
    def cin_file(self) -> File | None:
        """Return the remote `<Node>.cin` File once published by the server."""
        return self._cin_file

    def find_port(self, name: str) -> PortInstance | None:
        """Look up a provide or require PortInstance by name."""
        return self._ports_by_name.get(name)

    def find_provide_port(self, name: str) -> PortInstance | None:
        """Look up a provide PortInstance by name."""
        return self._provide_by_name.get(name)

    def find_require_port(self, name: str) -> PortInstance | None:
        """Look up a require PortInstance by name."""
        return self._require_by_name.get(name)

    def _resolve_port(self, identifier: PortInstance | str) -> PortInstance:
        """Resolve a PortInstance or port name to a PortInstance belonging to this node."""
        if isinstance(identifier, PortInstance):
            existing = self._ports_by_name.get(identifier.name)
            if existing is not identifier:
                raise ValueError(f"port '{identifier.name}' does not belong to node '{self.name}'")
            return identifier
        if isinstance(identifier, str):
            port = self._ports_by_name.get(identifier)
            if port is None:
                raise KeyError(f"port '{identifier}' not found in node '{self.name}'")
            return port
        raise TypeError(f"expected PortInstance or str, got {type(identifier).__name__}")

    def attach_to_file_manager(self, file_manager: FileManager) -> None:
        """Register `<Node>.apx` and `<Node>.out` (if applicable) with ``file_manager``."""
        self._file_manager = file_manager

        apx_info = FileInfo(name=f"{self.name}.apx", size=len(self._node_data.definition_bytes))
        self._definition_file = file_manager.create_local_file(apx_info)
        self._definition_file.on_open = self._on_definition_file_open

        if self._node_data.out_size > 0:
            out_info = FileInfo(name=f"{self.name}.out", size=self._node_data.out_size)
            self._out_file = file_manager.create_local_file(out_info)
            self._out_file.on_open = self._on_out_file_open

    def _on_definition_file_open(self, file_obj: File) -> None:
        """Transmit the full `.apx` definition bytes when the server opens `<Node>.apx`."""
        if self._file_manager is not None:
            self._file_manager.write_local_file(file_obj, 0, self._node_data.definition_bytes)

    def _on_out_file_open(self, file_obj: File) -> None:
        """Transmit the complete current `.out` snapshot when the server opens `<Node>.out`."""
        if self._file_manager is not None:
            self._file_manager.write_local_file(file_obj, 0, self._node_data.read_out_snapshot())

    def handle_remote_file_published(self, file_obj: File) -> bool:
        """Bind and open a server-published `.cout`, `.cin`, or `.in` file for this node.

        Returns:
            ``True`` if the file belonged to this node and was accepted, ``False`` otherwise.
        """
        if self._file_manager is None:
            return False

        apx_type = file_obj.apx_file_type
        if apx_type == ApxFileType.PROVIDE_PORT_COUNT and file_obj.size == self._node_data.cout_size:
            self._cout_file = file_obj
            file_obj.on_write = self._on_cout_file_write
            file_obj.on_revoke = self._on_cout_file_revoke
            self._file_manager.open_remote_file(file_obj)
            return True

        if apx_type == ApxFileType.REQUIRE_PORT_COUNT and file_obj.size == self._node_data.cin_size:
            self._cin_file = file_obj
            file_obj.on_write = self._on_cin_file_write
            file_obj.on_revoke = self._on_cin_file_revoke
            self._file_manager.open_remote_file(file_obj)
            return True

        if apx_type == ApxFileType.REQUIRE_PORT_DATA and file_obj.size == self._node_data.in_size:
            self._in_file = file_obj
            file_obj.on_write = self._on_in_file_write
            file_obj.on_revoke = self._on_in_file_revoke
            self._file_manager.open_remote_file(file_obj)
            return True

        return False

    def _on_cout_file_write(self, _file_obj: File, offset: int, data: bytes) -> None:
        """Handle incoming `<Node>.cout` writes and notify changed provide-port counts."""
        changes = self._node_data.update_cout_data(offset, data)
        if self.on_port_count_changed is not None:
            for port_id, new_count in changes:
                self.on_port_count_changed(self._provide_ports[port_id], new_count)

    def _on_cin_file_write(self, _file_obj: File, offset: int, data: bytes) -> None:
        """Handle incoming `<Node>.cin` writes and notify changed require-port counts."""
        changes = self._node_data.update_cin_data(offset, data)
        if self.on_port_count_changed is not None:
            for port_id, new_count in changes:
                self.on_port_count_changed(self._require_ports[port_id], new_count)

    def _on_in_file_write(self, _file_obj: File, offset: int, data: bytes) -> None:
        """Handle incoming `<Node>.in` writes and dispatch updated require ports."""
        self._node_data.write_in_data(offset, data)
        affected_ids = self._require_byte_map.lookup_range(offset, len(data))
        if self.on_require_port_written is not None:
            for port_id in affected_ids:
                port = self._require_ports[port_id]
                value = self._node_data.read_port(port)
                self.on_require_port_written(port, value)

    def _on_cout_file_revoke(self, _file_obj: File) -> None:
        """Reset provide-port connection counts to 0 when `<Node>.cout` is revoked."""
        self._cout_file = None
        changes = self._node_data.reset_cout_counts()
        if self.on_port_count_changed is not None:
            for port_id, new_count in changes:
                self.on_port_count_changed(self._provide_ports[port_id], new_count)

    def _on_cin_file_revoke(self, _file_obj: File) -> None:
        """Reset require-port connection counts to 0 when `<Node>.cin` is revoked."""
        self._cin_file = None
        changes = self._node_data.reset_cin_counts()
        if self.on_port_count_changed is not None:
            for port_id, new_count in changes:
                self.on_port_count_changed(self._require_ports[port_id], new_count)

    def _on_in_file_revoke(self, _file_obj: File) -> None:
        """Clear remote `.in` file handle when revoked."""
        self._in_file = None

    def reset_connection_counts(self) -> None:
        """Reset all provide and require port counts to 0 and fire change callbacks."""
        cout_changes = self._node_data.reset_cout_counts()
        cin_changes = self._node_data.reset_cin_counts()
        if self.on_port_count_changed is not None:
            for port_id, new_count in cin_changes:
                self.on_port_count_changed(self._require_ports[port_id], new_count)
            for port_id, new_count in cout_changes:
                self.on_port_count_changed(self._provide_ports[port_id], new_count)

    def read_port(self, port: PortInstance | str) -> Any:
        """Read and unpack the current value of a provide or require port."""
        resolved = self._resolve_port(port)
        return self._node_data.read_port(resolved)

    def write_port(self, port: PortInstance | str, value: Any) -> bytes:
        """Pack and store ``value`` on a provide port, transmitting a delta write if `.out` is open."""
        resolved = self._resolve_port(port)
        if not resolved.is_provide:
            raise ValueError(f"cannot write to require port '{self.name}.{resolved.name}'")
        packed = self._node_data.write_provide_port(resolved, value)
        if self._file_manager is not None and self._out_file is not None:
            self._file_manager.write_local_file(self._out_file, resolved.data_offset, packed)
        return packed

    def get_port_count(self, port: PortInstance | str) -> int:
        """Return the current remote connection count from `.cout` or `.cin`."""
        resolved = self._resolve_port(port)
        if resolved.is_provide:
            return self._node_data.get_provide_port_count(resolved.port_id)
        return self._node_data.get_require_port_count(resolved.port_id)

    def is_port_connected(self, port: PortInstance | str) -> bool:
        """Return True if at least one remote peer is connected to ``port``."""
        return self.get_port_count(port) > 0
