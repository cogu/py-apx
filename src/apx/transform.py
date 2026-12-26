"""Node transformation helpers for APX IDL v1.3 models.

Provides pure functional transformations on finalized :class:`apx.model.Node`
instances (or builder :class:`apx.base.Node` / raw APX IDL text):

- :func:`mirror_node`: Invert provide and require port directions.
- :func:`join_nodes`: Merge one or more nodes, deduplicating identical
  data types and rejecting conflicting types or duplicate port names.
- :func:`split_node`: Partition a node into head and optional tail nodes while
  preserving transitive data type dependencies and pruning unused data types.
- :func:`collect_referenced_data_types`: Gather transitive data type
  dependencies for a subset of ports.
- :func:`parse_port_name_list`: Parse line-based port lists supporting ``#``
  comments.
"""
from __future__ import annotations

from collections.abc import Sequence
import re
from typing import TypeAlias

import apx.base as apx_base
import apx.model as apx_model
from apx.parser.node import NodeParser
from apx.writer import Writer

NodeInput: TypeAlias = apx_model.Node | apx_base.Node | str

_VALID_NODE_NAME_RE = re.compile(r"^\w+$")


def _validate_node_name(name: str) -> str:
    """Validate that a node name is a valid APX identifier."""
    if not isinstance(name, str) or not _VALID_NODE_NAME_RE.match(name):
        raise ValueError(f"Invalid APX node name: {name!r}")
    return name


def _coerce_node(
    node: NodeInput,
    *,
    auto_upgrade: bool = False,
) -> apx_model.Node:
    """Convert an ``apx.model.Node``, ``apx.base.Node``, or APX text to a finalized model node."""
    if isinstance(node, str):
        return NodeParser().loads(node, auto_upgrade=auto_upgrade, sort=False)
    if isinstance(node, apx_base.Node):
        return NodeParser().from_base_node(node, sort=False)
    if isinstance(node, apx_model.Node):
        if not node.is_finalized:
            result = node.finalize(sort=False)
            if result != apx_base.NO_ERROR:
                raise ValueError(f"Failed to finalize model node '{node.name}': {result.name}")
        return node
    raise TypeError(
        f"Expected apx.model.Node, apx.base.Node, or str, got {type(node).__name__}"
    )


def _assemble_node(
    name: str,
    type_lines: Sequence[str],
    provide_lines: Sequence[str],
    require_lines: Sequence[str],
    *,
    sort: bool = True,
) -> apx_model.Node:
    """Parse assembled canonical APX/1.3 declaration lines into a finalized model node."""
    _validate_node_name(name)
    lines = ["APX/1.3", f'N"{name}"', *type_lines, *provide_lines, *require_lines]
    apx_text = "\n".join(lines) + "\n"
    return NodeParser().loads(apx_text, sort=sort)


def parse_port_name_list(text: str) -> list[str]:
    """Parse newline-separated port names, ignoring blank lines and ``#`` comments.

    Duplicate names are removed while preserving first-seen order.

    Args:
        text: Raw multi-line text containing one port name per line.

    Returns:
        Deduplicated list of port names in first-seen order.
    """
    names: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.partition("#")[0].strip()
        if line and line not in seen:
            seen.add(line)
            names.append(line)
    return names


def collect_referenced_data_types(
    node: apx_model.Node,
    ports: Sequence[apx_model.Port],
) -> list[apx_model.DataType]:
    """Collect all data types transitively referenced by ``ports``.

    Walks each port's root :class:`~apx.model.DataElement` tree and recursively
    follows type references into nested record fields and referenced
    :class:`~apx.model.DataType` declarations.

    Args:
        node: Owning :class:`~apx.model.Node` containing the data type table.
        ports: Subset of ports whose type dependencies should be collected.

    Returns:
        Referenced :class:`~apx.model.DataType` instances in their original
        declaration order within ``node.data_types``.
    """
    referenced_names: set[str] = set()

    def _resolve_ref(elem: apx_model.DataElement) -> apx_model.DataType | None:
        if elem.type_code == apx_base.TypeCode.TYPE_REF_PTR:
            if isinstance(elem.typeref, apx_model.DataType):
                return elem.typeref
            return None
        if elem.type_code == apx_base.TypeCode.TYPE_REF_NAME:
            if isinstance(elem.typeref, str):
                return node.data_type_map.get(elem.typeref)
            return None
        if elem.type_code == apx_base.TypeCode.TYPE_REF_ID:
            if isinstance(elem.typeref, int) and 0 <= elem.typeref < len(node.data_types):
                return node.data_types[elem.typeref]
            return None
        return None

    def _visit_element(elem: apx_model.DataElement | None) -> None:
        if elem is None:
            return
        if elem.type_code == apx_base.TypeCode.RECORD and elem.elements is not None:
            for child in elem.elements:
                _visit_element(child)
            return
        data_type = _resolve_ref(elem)
        if data_type is not None and data_type.name not in referenced_names:
            referenced_names.add(data_type.name)
            _visit_element(data_type.data_element)

    for port in ports:
        _visit_element(port.data_element)

    return [dt for dt in node.data_types if dt.name in referenced_names]


def mirror_node(
    node: NodeInput,
    *,
    name: str | None = None,
    sort: bool = True,
    auto_upgrade: bool = False,
) -> apx_model.Node:
    """Create a mirrored copy of an APX node with provide and require ports inverted.

    Every :class:`~apx.model.ProvidePort` becomes a
    :class:`~apx.model.RequirePort` and vice versa. All data types, port
    signatures, initializers, parameter flags, and queue lengths are preserved.

    Args:
        node: Source :class:`~apx.model.Node`, builder :class:`~apx.base.Node`,
            or APX IDL text string.
        name: Optional new node name. Defaults to ``node.name``.
        sort: Whether to sort data types and ports alphabetically in the
            resulting node. Defaults to ``True``.
        auto_upgrade: Automatically upgrade compatible ``APX/1.2`` string input
            to ``APX/1.3``. Defaults to ``False``.

    Returns:
        A newly finalized mirrored :class:`~apx.model.Node`.

    Raises:
        TypeError: If ``node`` is not a supported node input type.
        ValueError: If ``name`` is not a valid APX node identifier.
    """
    src = _coerce_node(node, auto_upgrade=auto_upgrade)
    target_name = src.name if name is None else name
    writer = Writer(version="APX/1.3", compact=False)

    type_lines = [writer.format_data_type(dt, node=src) for dt in src.data_types]
    # Original require ports become provide ports; original provide ports become require ports.
    provide_lines = [writer.format_port(port, node=src, mirror=True) for port in src.require_ports]
    require_lines = [writer.format_port(port, node=src, mirror=True) for port in src.provide_ports]

    return _assemble_node(target_name, type_lines, provide_lines, require_lines, sort=sort)


def join_nodes(
    nodes: Sequence[NodeInput],
    name: str | None = None,
    *,
    sort: bool = True,
    mirror: bool = False,
    auto_upgrade: bool = False,
) -> apx_model.Node:
    """Merge one or more APX nodes into a single unified node.

    Identical :class:`~apx.model.DataType` definitions (compared by canonical
    APX/1.3 representation with named type references) are deduplicated.
    Conflicting data type definitions with the same name or duplicate port names
    raise :class:`ValueError`.

    Args:
        nodes: Non-empty sequence of :class:`~apx.model.Node`,
            :class:`~apx.base.Node`, or APX IDL text strings to merge.
        name: Name of the merged node. Defaults to the first input node's name.
        sort: Whether to sort data types and ports alphabetically in the
            resulting node. Defaults to ``True``.
        mirror: If ``True``, invert provide and require ports in the merged
            node. Defaults to ``False``.
        auto_upgrade: Automatically upgrade compatible ``APX/1.2`` string inputs
            to ``APX/1.3``. Defaults to ``False``.

    Returns:
        A newly finalized merged :class:`~apx.model.Node`.

    Raises:
        ValueError: If ``nodes`` is empty, ``name`` is invalid, two input nodes
            define the same data type differently, or a port name appears more
            than once across the input nodes.
        TypeError: If any entry in ``nodes`` is not a supported node input type.
    """
    if not nodes:
        raise ValueError("At least one input node is required to join")

    coerced_nodes = [_coerce_node(item, auto_upgrade=auto_upgrade) for item in nodes]
    target_name = coerced_nodes[0].name if name is None else name
    writer = Writer(version="APX/1.3", compact=False)

    type_defs: dict[str, str] = {}
    type_lines: list[str] = []
    seen_ports: set[str] = set()
    provide_lines: list[str] = []
    require_lines: list[str] = []

    for src in coerced_nodes:
        for dt in src.data_types:
            canonical = writer.format_data_type(dt, node=src)
            existing = type_defs.get(dt.name)
            if existing is None:
                type_defs[dt.name] = canonical
                type_lines.append(canonical)
            elif existing != canonical:
                raise ValueError(
                    f"Conflicting DataType definition for '{dt.name}': "
                    f"'{existing}' vs '{canonical}'"
                )

        for port in src.provide_ports:
            if port.name in seen_ports:
                raise ValueError(f"Duplicate port name '{port.name}' while joining nodes")
            seen_ports.add(port.name)
            line = writer.format_port(port, node=src, mirror=mirror)
            if mirror:
                require_lines.append(line)
            else:
                provide_lines.append(line)

        for port in src.require_ports:
            if port.name in seen_ports:
                raise ValueError(f"Duplicate port name '{port.name}' while joining nodes")
            seen_ports.add(port.name)
            line = writer.format_port(port, node=src, mirror=mirror)
            if mirror:
                provide_lines.append(line)
            else:
                require_lines.append(line)

    return _assemble_node(target_name, type_lines, provide_lines, require_lines, sort=sort)


def split_node(
    node: NodeInput,
    port_names: Sequence[str],
    *,
    head_name: str = "Head",
    tail_name: str | None = None,
    sort: bool = True,
    mirror: bool = False,
    strict: bool = False,
    auto_upgrade: bool = False,
) -> tuple[apx_model.Node, apx_model.Node | None]:
    """Split an APX node into a head node and an optional tail node.

    Ports matching ``port_names`` are copied into the head node; all remaining
    ports are copied into the tail node when ``tail_name`` is provided. Each
    resulting node includes only the :class:`~apx.model.DataType` definitions
    transitively referenced by its own ports, pruning unused data types.

    Args:
        node: Source :class:`~apx.model.Node`, builder :class:`~apx.base.Node`,
            or APX IDL text string.
        port_names: Port names to include in the head node.
        head_name: Name of the resulting head node. Defaults to ``"Head"``.
        tail_name: Optional name of the tail node containing all remaining
            ports. When ``None``, no tail node is created and the second tuple
            element is ``None``.
        sort: Whether to sort data types and ports alphabetically in the
            resulting nodes. Defaults to ``True``.
        mirror: If ``True``, invert provide and require ports in both the head
            and tail nodes. Defaults to ``False``.
        strict: If ``True``, raise :class:`ValueError` when any name in
            ``port_names`` does not exist in ``node``. Defaults to ``False``.
        auto_upgrade: Automatically upgrade compatible ``APX/1.2`` string input
            to ``APX/1.3``. Defaults to ``False``.

    Returns:
        A tuple ``(head_node, tail_node)`` where ``tail_node`` is ``None`` when
        ``tail_name`` is ``None``.

    Raises:
        ValueError: If ``head_name`` or ``tail_name`` is invalid, or if
            ``strict=True`` and one or more requested port names are not found.
        TypeError: If ``node`` is not a supported node input type.
    """
    src = _coerce_node(node, auto_upgrade=auto_upgrade)
    writer = Writer(version="APX/1.3", compact=False)

    requested_names: list[str] = []
    requested_set: set[str] = set()
    for port_name in port_names:
        if port_name not in requested_set:
            requested_set.add(port_name)
            requested_names.append(port_name)

    missing = [port_name for port_name in requested_names if port_name not in src.port_map]
    if strict and missing:
        missing_str = ", ".join(missing)
        raise ValueError(f"Unknown port name(s) in node '{src.name}': {missing_str}")

    head_ports: list[apx_model.Port] = []
    selected_names: set[str] = set()
    for port_name in requested_names:
        port = src.port_map.get(port_name)
        if port is not None:
            head_ports.append(port)
            selected_names.add(port.name)

    def _build_subset(target_name: str, ports: Sequence[apx_model.Port]) -> apx_model.Node:
        used_types = collect_referenced_data_types(src, ports)
        type_lines = [writer.format_data_type(dt, node=src) for dt in used_types]
        provide_lines: list[str] = []
        require_lines: list[str] = []
        for port in ports:
            line = writer.format_port(port, node=src, mirror=mirror)
            is_provide = port.port_type == apx_base.PortType.PROVIDE
            if mirror:
                is_provide = not is_provide
            if is_provide:
                provide_lines.append(line)
            else:
                require_lines.append(line)
        return _assemble_node(target_name, type_lines, provide_lines, require_lines, sort=sort)

    head_node = _build_subset(head_name, head_ports)

    if tail_name is None:
        return head_node, None

    all_ports: list[apx_model.Port] = [*src.provide_ports, *src.require_ports]
    tail_ports = [port for port in all_ports if port.name not in selected_names]
    tail_node = _build_subset(tail_name, tail_ports)
    return head_node, tail_node


__all__ = [
    "NodeInput",
    "collect_referenced_data_types",
    "join_nodes",
    "mirror_node",
    "parse_port_name_list",
    "split_node",
]
