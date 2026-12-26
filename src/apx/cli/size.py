"""Command-line interface (``apx-size``) for calculating APX node wire sizes."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import sys

from apx._version import __version__
import apx.base as apx_base
from apx.exception import ParseError, VersionError
import apx.model as apx_model
from apx.parser.node import NodeParser
import apx.vm.base as apx_vm_base
from apx.vm.compiler import Compiler
import apx.vm.program as apx_vm_program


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


def calculate_node_sizes(node: apx_model.Node) -> tuple[int, int]:
    """Compute total ``(in_data_size, out_data_size)`` in bytes for a node.

    Args:
        node: Finalized :class:`~apx.model.Node`.

    Returns:
        Tuple ``(in_data_size, out_data_size)`` corresponding to the node's
        ``.in`` (require ports) and ``.out`` (provide ports) virtual files.
    """
    in_data_size = sum(
        get_port_data_size(port, apx_vm_base.ProgramType.UNPACK)
        for port in node.require_ports
    )
    out_data_size = sum(
        get_port_data_size(port, apx_vm_base.ProgramType.PACK)
        for port in node.provide_ports
    )
    return in_data_size, out_data_size


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the ``argparse.ArgumentParser`` for ``apx-size``."""
    arg_parser = argparse.ArgumentParser(
        prog="apx-size",
        description="Calculate and print serialized data sizes (.in / .out) of an APX node.",
    )
    arg_parser.add_argument(
        "input_file",
        nargs="?",
        default="-",
        help="Path to input file (.apx) or '-' for stdin (default: '-').",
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

    try:
        if args.input_file == "-":
            if sys.stdin.isatty():
                arg_parser.print_help()
                return 1
            text = sys.stdin.read()
        else:
            text = Path(args.input_file).read_text(encoding="utf-8")

        node = NodeParser().loads(text, auto_upgrade=args.upgrade_v12)
        in_size, out_size = calculate_node_sizes(node)
        print(f"in:\t{in_size:d}\tout:\t{out_size:d}")
        return 0
    except (OSError, ParseError, VersionError, ValueError) as exc:
        print(f"apx-size: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
