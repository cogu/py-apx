"""Command-line interface (``apx-transform``) for offline APX IDL transformations."""
from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
import re
import sys

from apx._version import __version__
from apx.exception import ParseError, VersionError
import apx.model as apx_model
from apx.parser import NodeParser, inspect_v12_text
from apx.transform import join_nodes, mirror_node, parse_port_name_list, split_node
from apx.writer import Writer, upgrade_v12_text

_VALID_NAME_RE = re.compile(r"^\w+$")


def _derive_node_name(
    file_path: str | None,
    explicit_name: str | None,
    default_name: str,
) -> str:
    """Derive a valid APX node name from an explicit flag, file stem, or default."""
    if explicit_name is not None:
        return explicit_name
    if file_path is None or file_path == "-":
        return default_name
    stem = Path(file_path).stem
    if _VALID_NAME_RE.match(stem):
        return stem
    sanitized = re.sub(r"\W+", "_", stem).strip("_")
    return sanitized if sanitized else default_name


def _read_single_input(input_file: str, parser: argparse.ArgumentParser) -> str | None:
    """Read text from a file path or stdin (``'-'``); return ``None`` if stdin is a TTY."""
    if input_file == "-":
        if sys.stdin.isatty():
            parser.print_help()
            return None
        return sys.stdin.read()
    return Path(input_file).read_text(encoding="utf-8")


def _write_text_output(text: str, *, input_file: str, output_file: str | None) -> None:
    """Write APX text to stdout or a destination file with LF endings."""
    payload = text if text.endswith("\n") else text + "\n"
    if output_file == "-" or (output_file is None and input_file == "-"):
        sys.stdout.write(payload)
    else:
        out_path = output_file if output_file is not None else input_file
        Path(out_path).write_text(payload, encoding="utf-8", newline="\n")


def _serialize_node(node: apx_model.Node, *, compact: bool = False) -> str:
    """Serialize a finalized model node to canonical APX/1.3 text with trailing newline."""
    text = Writer(version="APX/1.3", compact=compact).write_str(node)
    return text if text.endswith("\n") else text + "\n"


def _add_common_io_args(subparser: argparse.ArgumentParser) -> None:
    """Attach standard single- or multi-file input, ``-o/--output``, and ``--upgrade-v12`` options."""
    subparser.add_argument(
        "input_files",
        nargs="*",
        default=["-"],
        metavar="input_file",
        help="Path(s) to input .apx file(s) or '-' for stdin (default: '-').",
    )
    subparser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default=None,
        help="Output file path (single input only; default: stdout for stdin or overwrite input file; '-' for stdout).",
    )
    subparser.add_argument(
        "--upgrade-v12",
        action="store_true",
        help="Silently auto-upgrade compatible APX/1.2 input to APX/1.3.",
    )


def _resolve_batch_inputs(
    args: argparse.Namespace,
    *,
    allow_output_for_multi: bool = False,
) -> list[str]:
    """Validate and return the list of input paths for single/batch transform actions."""
    inputs: list[str] = args.input_files if args.input_files else ["-"]
    if len(inputs) > 1:
        if "-" in inputs:
            raise ValueError("Standard input ('-') cannot be combined with multiple input files")
        if not allow_output_for_multi and args.output_file is not None:
            raise ValueError("-o/--output cannot be used with multiple input files (files are updated in place)")
    return inputs


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the top-level ``argparse.ArgumentParser`` for ``apx-transform``."""
    parser = argparse.ArgumentParser(
        prog="apx-transform",
        description="Transform, merge, split, format, and upgrade APX IDL (.apx) files.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(
        dest="action",
        metavar="<action>",
        required=True,
    )

    # join
    join_parser = subparsers.add_parser(
        "join",
        help="Merge one or more APX files into a single node.",
        description="Merge one or more APX files into a single APX/1.3 node.",
    )
    join_parser.add_argument(
        "inputs",
        nargs="+",
        help="One or more input .apx files (or '-' for stdin).",
    )
    join_parser.add_argument(
        "-n",
        "--name",
        default=None,
        help="Name of the merged APX node (required when joining multiple files).",
    )
    join_parser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default="-",
        help="Output file path or '-' for stdout (default: '-').",
    )
    join_parser.add_argument(
        "--sort",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Sort data types and ports alphabetically (default: --sort).",
    )
    join_parser.add_argument(
        "--mirror",
        action="store_true",
        help="Invert provide and require ports in the merged node.",
    )
    join_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact numeric type references (T[0]) instead of named references.",
    )
    join_parser.add_argument(
        "--upgrade-v12",
        action="store_true",
        help="Silently auto-upgrade compatible APX/1.2 inputs to APX/1.3.",
    )
    join_parser.set_defaults(subparser=join_parser)

    # split
    split_parser = subparsers.add_parser(
        "split",
        help="Split an APX node into head and optional tail nodes.",
        description="Split selected ports into a head node and remaining ports into an optional tail node.",
    )
    split_parser.add_argument(
        "input_file",
        help="Input .apx file to split (or '-' for stdin).",
    )
    split_parser.add_argument(
        "port_names",
        nargs="*",
        help="Port names to include in the head node.",
    )
    split_parser.add_argument(
        "-f",
        "--file",
        dest="port_file",
        default=None,
        help="Read head port names from a text file (one per line; '#' comments ignored).",
    )
    split_parser.add_argument(
        "--head",
        default=None,
        help="Output .apx file for the head node (default: stdout).",
    )
    split_parser.add_argument(
        "--tail",
        default=None,
        help="Optional output .apx file for the tail node containing remaining ports.",
    )
    split_parser.add_argument(
        "--head-name",
        "--head_name",
        dest="head_name",
        default=None,
        help="Explicit APX node name for the head node (default: derived from --head or 'Head').",
    )
    split_parser.add_argument(
        "--tail-name",
        "--tail_name",
        dest="tail_name",
        default=None,
        help="Explicit APX node name for the tail node (default: derived from --tail or 'Tail').",
    )
    split_parser.add_argument(
        "--sort",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Sort data types and ports alphabetically (default: --sort).",
    )
    split_parser.add_argument(
        "--mirror",
        action="store_true",
        help="Invert provide and require ports in both head and tail outputs.",
    )
    split_parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with an error if any requested port name is not present in the input node.",
    )
    split_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact numeric type references (T[0]) instead of named references.",
    )
    split_parser.add_argument(
        "--upgrade-v12",
        action="store_true",
        help="Silently auto-upgrade compatible APX/1.2 input to APX/1.3.",
    )
    split_parser.set_defaults(subparser=split_parser)

    # mirror
    mirror_parser = subparsers.add_parser(
        "mirror",
        help="Invert provide and require ports on an APX node.",
        description="Mirror an APX node by swapping provide (P) and require (R) ports.",
    )
    _add_common_io_args(mirror_parser)
    mirror_parser.add_argument(
        "-n",
        "--name",
        default=None,
        help="Optional new name for the mirrored APX node.",
    )
    mirror_parser.add_argument(
        "--sort",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Sort data types and ports alphabetically (default: --sort).",
    )
    mirror_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact numeric type references (T[0]) instead of named references.",
    )
    mirror_parser.set_defaults(subparser=mirror_parser)

    # compact
    compact_parser = subparsers.add_parser(
        "compact",
        help="Rewrite an APX file with compact numeric type references (T[0]).",
        description="Compact an APX file by using index-based type references.",
    )
    _add_common_io_args(compact_parser)
    compact_parser.add_argument(
        "--sort",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Sort data types and ports alphabetically (default: --sort).",
    )
    compact_parser.add_argument(
        "--mirror",
        action="store_true",
        help="Invert provide and require ports in the output node.",
    )
    compact_parser.set_defaults(subparser=compact_parser)

    # normalize
    normalize_parser = subparsers.add_parser(
        "normalize",
        help="Sort declarations and rewrite type references in named form (T[\"Name\"]).",
        description="Normalize an APX file by sorting elements and using named type references.",
    )
    _add_common_io_args(normalize_parser)
    normalize_parser.add_argument(
        "--mirror",
        action="store_true",
        help="Invert provide and require ports in the output node.",
    )
    normalize_parser.set_defaults(subparser=normalize_parser)

    # upgrade
    upgrade_parser = subparsers.add_parser(
        "upgrade",
        help="Inspect or upgrade legacy APX/1.2 files to APX/1.3.",
        description="Inspect or upgrade legacy APX/1.2 files to canonical APX/1.3.",
    )
    upgrade_parser.add_argument(
        "input_files",
        nargs="*",
        default=["-"],
        metavar="input_file",
        help="Path(s) to input .apx file(s) or '-' for stdin (default: '-').",
    )
    upgrade_parser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default=None,
        help="Output file path (single input only; default: stdout for stdin or overwrite input file; '-' for stdout).",
    )
    upgrade_parser.add_argument(
        "--check",
        action="store_true",
        help="Inspect only and print migration report without modifying files.",
    )
    upgrade_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact numeric type references (T[0]) in upgraded APX/1.3 output.",
    )
    upgrade_parser.set_defaults(subparser=upgrade_parser)

    return parser


def _cmd_join(args: argparse.Namespace) -> int:
    if len(args.inputs) > 1 and args.name is None:
        raise ValueError("-n/--name is required when joining multiple APX files")

    texts: list[str] = []
    stdin_used = False
    for path_str in args.inputs:
        if path_str == "-":
            if stdin_used:
                raise ValueError("Standard input ('-') can only be specified once")
            stdin_used = True
            text = _read_single_input("-", args.subparser)
            if text is None:
                return 1
            texts.append(text)
        else:
            texts.append(Path(path_str).read_text(encoding="utf-8"))

    merged = join_nodes(
        texts,
        name=args.name,
        sort=args.sort,
        mirror=args.mirror,
        auto_upgrade=args.upgrade_v12,
    )
    rendered = _serialize_node(merged, compact=args.compact)
    _write_text_output(rendered, input_file="-", output_file=args.output_file)
    return 0


def _cmd_split(args: argparse.Namespace) -> int:
    if args.port_file is None and not args.port_names:
        args.subparser.print_help()
        return 1

    text = _read_single_input(args.input_file, args.subparser)
    if text is None:
        return 1

    requested_ports: list[str] = []
    if args.port_file is not None:
        requested_ports.extend(parse_port_name_list(Path(args.port_file).read_text(encoding="utf-8")))
    requested_ports.extend(args.port_names)

    head_name = _derive_node_name(args.head, args.head_name, "Head")
    tail_name = (
        _derive_node_name(args.tail, args.tail_name, "Tail")
        if args.tail is not None
        else None
    )

    head_node, tail_node = split_node(
        text,
        requested_ports,
        head_name=head_name,
        tail_name=tail_name,
        sort=args.sort,
        mirror=args.mirror,
        strict=args.strict,
        auto_upgrade=args.upgrade_v12,
    )

    head_text = _serialize_node(head_node, compact=args.compact)
    if args.head is None or args.head == "-":
        sys.stdout.write(head_text)
    else:
        Path(args.head).write_text(head_text, encoding="utf-8", newline="\n")

    if tail_node is not None and args.tail is not None:
        tail_text = _serialize_node(tail_node, compact=args.compact)
        Path(args.tail).write_text(tail_text, encoding="utf-8", newline="\n")

    return 0


def _cmd_mirror(args: argparse.Namespace) -> int:
    inputs = _resolve_batch_inputs(args)
    if len(inputs) > 1 and args.name is not None:
        raise ValueError("-n/--name cannot be used with multiple input files")
    for input_file in inputs:
        text = _read_single_input(input_file, args.subparser)
        if text is None:
            return 1
        mirrored = mirror_node(
            text,
            name=args.name,
            sort=args.sort,
            auto_upgrade=args.upgrade_v12,
        )
        rendered = _serialize_node(mirrored, compact=args.compact)
        _write_text_output(rendered, input_file=input_file, output_file=args.output_file)
    return 0


def _cmd_compact(args: argparse.Namespace) -> int:
    inputs = _resolve_batch_inputs(args)
    for input_file in inputs:
        text = _read_single_input(input_file, args.subparser)
        if text is None:
            return 1
        if args.mirror:
            node = mirror_node(text, sort=args.sort, auto_upgrade=args.upgrade_v12)
        else:
            node = NodeParser().loads(text, auto_upgrade=args.upgrade_v12, sort=args.sort)
        rendered = _serialize_node(node, compact=True)
        _write_text_output(rendered, input_file=input_file, output_file=args.output_file)
    return 0


def _cmd_normalize(args: argparse.Namespace) -> int:
    inputs = _resolve_batch_inputs(args)
    for input_file in inputs:
        text = _read_single_input(input_file, args.subparser)
        if text is None:
            return 1
        if args.mirror:
            node = mirror_node(text, sort=True, auto_upgrade=args.upgrade_v12)
        else:
            node = NodeParser().loads(text, auto_upgrade=args.upgrade_v12, sort=True)
        rendered = _serialize_node(node, compact=False)
        _write_text_output(rendered, input_file=input_file, output_file=args.output_file)
    return 0


def _cmd_upgrade(args: argparse.Namespace) -> int:
    inputs = _resolve_batch_inputs(args, allow_output_for_multi=args.check)
    exit_code = 0
    for input_file in inputs:
        text = _read_single_input(input_file, args.subparser)
        if text is None:
            return 1
        if args.check:
            report = inspect_v12_text(text)
            prefix = f"{input_file}: " if len(inputs) > 1 else ""
            print(f"{prefix}{report.format_message()}")
            if report.is_v12 and not report.can_auto_upgrade:
                exit_code = 1
            continue

        upgraded, _report = upgrade_v12_text(text, compact=args.compact)
        _write_text_output(upgraded, input_file=input_file, output_file=args.output_file)
    return exit_code


_DISPATCH = {
    "join": _cmd_join,
    "split": _cmd_split,
    "mirror": _cmd_mirror,
    "compact": _cmd_compact,
    "normalize": _cmd_normalize,
    "upgrade": _cmd_upgrade,
}


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the ``apx-transform`` CLI and return a POSIX exit code."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    handler = _DISPATCH[args.action]
    try:
        return handler(args)
    except (OSError, ParseError, VersionError, ValueError, TypeError) as exc:
        print(f"apx-transform: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
