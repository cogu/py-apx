"""Command-line interface (``apx-size``) for calculating APX node virtual-file sizes."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from typing import Any

from apx._version import __version__
import apx.base as apx_base
from apx.exception import ParseError, VersionError
from apx.generator.packaging import compress_definition
import apx.model as apx_model
from apx.parser.node import NodeParser, TypeRefStyle
from apx.runtime.node_data import PORT_COUNT_ENTRY_SIZE
import apx.vm.base as apx_vm_base
from apx.vm.compiler import Compiler
import apx.vm.program as apx_vm_program
from apx.writer import Writer


def _unit(count: int, singular: str) -> str:
    """Return ``singular`` for 1 and ``singular + 's'`` otherwise."""
    return singular if count == 1 else f"{singular}s"


def _has_type_references(node: apx_model.Node) -> bool:
    """Return True if any data type or port in a finalized node references a DataType."""
    def _visit(elem: apx_model.DataElement | None) -> bool:
        if elem is None:
            return False
        if elem.type_code in (
            apx_base.TypeCode.TYPE_REF_PTR,
            apx_base.TypeCode.TYPE_REF_NAME,
            apx_base.TypeCode.TYPE_REF_ID,
        ):
            return True
        if elem.type_code == apx_base.TypeCode.RECORD and elem.elements is not None:
            return any(_visit(child) for child in elem.elements)
        return False

    return any(_visit(dt.data_element) for dt in node.data_types) or any(
        _visit(port.data_element) for port in (*node.provide_ports, *node.require_ports)
    )


@dataclass(frozen=True)
class NodeSizes:
    """Serialized byte sizes and port counts of an APX node's virtual files.

    Attributes:
        apx: Uncompressed size in bytes of the ``.apx`` definition file.
        apx_compressed: Zlib-compressed (level 9) size in bytes of the ``.apx``
            definition file.
        in_data: Size in bytes of the ``.in`` require-port data file.
        out_data: Size in bytes of the ``.out`` provide-port data file.
        cin: Size in bytes of the ``.cin`` require-port connection-count file.
        cout: Size in bytes of the ``.cout`` provide-port connection-count file.
        require_ports: Number of require ports.
        provide_ports: Number of provide ports.
        type_references: Type reference style used in the ``.apx`` definition
            (``"name"``, ``"index"``, ``"mixed"``, or ``"none"``).
    """

    apx: int
    apx_compressed: int
    in_data: int
    out_data: int
    cin: int
    cout: int
    require_ports: int = 0
    provide_ports: int = 0
    type_references: TypeRefStyle = "none"

    @property
    def apx_compressed_percent(self) -> float:
        """Compressed ``.apx`` size as a percentage of the uncompressed size."""
        if self.apx == 0:
            return 0.0
        return (self.apx_compressed / self.apx) * 100.0

    @property
    def total(self) -> int:
        """Total uncompressed serialized byte size across all five virtual files."""
        return self.apx + self.in_data + self.out_data + self.cin + self.cout

    def to_dict(self, *, filename: str | None = None, node_name: str | None = None) -> dict[str, Any]:
        """Convert sizes to a JSON-serializable dictionary."""
        result: dict[str, Any] = {}
        if filename is not None:
            result["file"] = filename
        if node_name is not None:
            result["node"] = node_name
        result.update({
            "type_references": self.type_references,
            "apx": self.apx,
            "apx_compressed": self.apx_compressed,
            "apx_compressed_percent": round(self.apx_compressed_percent, 1),
            "in": self.in_data,
            "out": self.out_data,
            "cin": self.cin,
            "cout": self.cout,
            "require_ports": self.require_ports,
            "provide_ports": self.provide_ports,
        })
        return result


def get_port_data_size(port: apx_model.Port, program_type: apx_vm_base.ProgramType) -> int:
    """Compute the serialized byte size of a single APX port.

    Args:
        port: Finalized require or provide port.
        program_type: VM program direction (``PACK`` for provide ports,
            ``UNPACK`` for require ports).

    Returns:
        Serialized byte size including queue length prefix and queue slots when
        the port is queued.

    Raises:
        ValueError: If the port has no effective element or fails compilation.
    """
    compiler = Compiler()
    if port.effective_element is None:
        raise ValueError(f"Port '{port.name}' has no effective element")
    rc, elem_size = compiler.compile_data_element(program_type, port.effective_element)
    if rc != apx_base.NO_ERROR:
        raise ValueError(f"Error calculating size for port '{port.name}': {rc.name}")
    if port.queue_len > 0:
        queue_variant = apx_vm_program.calc_data_variant(port.queue_len)
        queue_size_bytes = apx_vm_program.get_size_by_variant(queue_variant)
        return queue_size_bytes + elem_size * port.queue_len
    return elem_size


def calculate_node_sizes(
    node: apx_model.Node,
    *,
    definition_bytes: bytes | None = None,
    type_references: TypeRefStyle | None = None,
) -> NodeSizes:
    """Compute serialized virtual-file sizes in bytes for an APX node.

    Args:
        node: Finalized :class:`~apx.model.Node`.
        definition_bytes: Optional raw UTF-8 ``.apx`` definition bytes used to
            measure uncompressed and zlib-compressed ``.apx`` sizes. When
            ``None``, serializes ``node`` as canonical APX/1.3 text.
        type_references: Optional type reference style (``"name"``,
            ``"index"``, ``"mixed"``, or ``"none"``). When ``None``, infers
            ``"name"`` if the node contains type references and ``"none"``
            otherwise.

    Returns:
        :class:`NodeSizes` for ``.apx`` (uncompressed and zlib-compressed),
        ``.in``, ``.out``, ``.cin``, and ``.cout``.
    """
    if definition_bytes is None:
        apx_text = Writer(version="APX/1.3").write_str(node)
        if not apx_text.endswith("\n"):
            apx_text += "\n"
        raw_def = apx_text.encode("utf-8")
    else:
        raw_def = definition_bytes

    resolved_refs: TypeRefStyle = (
        type_references
        if type_references is not None
        else ("name" if _has_type_references(node) else "none")
    )

    apx_size = len(raw_def)
    apx_compressed_size = len(compress_definition(raw_def))

    in_data_size = sum(
        get_port_data_size(port, apx_vm_base.ProgramType.UNPACK)
        for port in node.require_ports
    )
    out_data_size = sum(
        get_port_data_size(port, apx_vm_base.ProgramType.PACK)
        for port in node.provide_ports
    )
    num_require = len(node.require_ports)
    num_provide = len(node.provide_ports)
    cin_size = num_require * PORT_COUNT_ENTRY_SIZE
    cout_size = num_provide * PORT_COUNT_ENTRY_SIZE
    return NodeSizes(
        apx=apx_size,
        apx_compressed=apx_compressed_size,
        in_data=in_data_size,
        out_data=out_data_size,
        cin=cin_size,
        cout=cout_size,
        require_ports=num_require,
        provide_ports=num_provide,
        type_references=resolved_refs,
    )


def format_node_sizes(filename: str, sizes: NodeSizes) -> str:
    """Format a node's virtual-file sizes as a sectioned multi-line report.

    Args:
        filename: Display filename for the header line (without directories).
        sizes: Calculated :class:`NodeSizes`.

    Returns:
        Multi-line formatted report string without a trailing newline.
    """
    labels = {
        "apx": "Uncompressed(.apx):",
        "apx_compressed": "Compressed(.apx):",
        "in": "Input(.in):",
        "out": "Output(.out):",
        "cin": "Input(.cin):",
        "cout": "Output(.cout):",
    }
    label_width = max(len(label) for label in labels.values())
    val_width = max(
        len(str(v))
        for v in (
            sizes.apx,
            sizes.apx_compressed,
            sizes.in_data,
            sizes.out_data,
            sizes.cin,
            sizes.cout,
        )
    )
    pct = round(sizes.apx_compressed_percent)

    def _row(key: str, value: int, note: str = "") -> str:
        unit = _unit(value, "byte")
        suffix = f" {note}" if note else ""
        return f"  {labels[key]:<{label_width}}  {value:>{val_width}d} {unit}{suffix}"

    req_note = f"({sizes.require_ports} {_unit(sizes.require_ports, 'port')})"
    prov_note = f"({sizes.provide_ports} {_unit(sizes.provide_ports, 'port')})"

    return "\n".join([
        filename,
        "",
        "Definition",
        _row("apx", sizes.apx),
        _row("apx_compressed", sizes.apx_compressed, f"({pct}%)"),
        "",
        "Data",
        _row("in", sizes.in_data),
        _row("out", sizes.out_data),
        "",
        "Port count",
        _row("cin", sizes.cin, req_note),
        _row("cout", sizes.cout, prov_note),
    ])


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the ``argparse.ArgumentParser`` for ``apx-size``."""
    arg_parser = argparse.ArgumentParser(
        prog="apx-size",
        description="Calculate and print serialized virtual-file sizes (.apx, .in, .out, .cin, .cout) of APX nodes.",
    )
    arg_parser.add_argument(
        "input_files",
        nargs="*",
        default=["-"],
        help="Path(s) to input .apx file(s) or '-' for stdin (default: '-').",
    )
    arg_parser.add_argument(
        "--json",
        action="store_true",
        help="Emit machine-readable JSON output.",
    )
    arg_parser.add_argument(
        "--upgrade-v12",
        action="store_true",
        help="Silently auto-upgrade compatible APX/1.2 input to APX/1.3.",
    )
    arg_parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    return arg_parser


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the ``apx-size`` CLI and return a POSIX exit code."""
    arg_parser = build_arg_parser()
    args = arg_parser.parse_args(argv)
    inputs: list[str] = args.input_files if args.input_files else ["-"]

    try:
        entries: list[tuple[str, str, NodeSizes]] = []
        stdin_used = False
        for input_file in inputs:
            if input_file == "-":
                if stdin_used:
                    raise ValueError("Standard input ('-') can only be specified once")
                stdin_used = True
                if sys.stdin.isatty():
                    arg_parser.print_help()
                    return 1
                text = sys.stdin.read()
                display_name = None
            else:
                path = Path(input_file)
                text = path.read_text(encoding="utf-8")
                display_name = path.name

            parser = NodeParser()
            node = parser.loads(text, auto_upgrade=args.upgrade_v12)
            upgraded_from_v12 = parser.upgrade_report is not None and parser.upgrade_report.is_v12
            definition_bytes = None if upgraded_from_v12 else text.encode("utf-8")
            ref_style: TypeRefStyle | None = None if upgraded_from_v12 else parser.type_reference_style

            sizes = calculate_node_sizes(
                node,
                definition_bytes=definition_bytes,
                type_references=ref_style,
            )
            header_name = display_name if display_name is not None else f"{node.name}.apx"
            entries.append((header_name, node.name, sizes))

        if args.json:
            dicts = [
                sizes.to_dict(filename=fname, node_name=nname)
                for fname, nname, sizes in entries
            ]
            payload: Any = dicts[0] if len(dicts) == 1 else dicts
            print(json.dumps(payload, indent=2))
        else:
            blocks = [format_node_sizes(fname, sizes) for fname, _nname, sizes in entries]
            print("\n\n---\n\n".join(blocks))
        return 0
    except (OSError, ParseError, VersionError, ValueError) as exc:
        print(f"apx-size: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
