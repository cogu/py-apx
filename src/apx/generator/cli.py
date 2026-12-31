"""Command-line interface (``apx-gen``) for generating static C APX nodes."""
from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
import json
from pathlib import Path
import sys
from typing import Any, Literal, cast

from apx._version import __version__
from apx.generator.config import CallbackConfig, GeneratedFiles, GeneratorConfig
from apx.generator.node_generator import NodeGenerator
from apx.generator.type_generator import TypeHeaderGenerator
from apx.parser.node import NodeParser

_CALLBACK_KEYS = frozenset({"require_ports", "provide_count", "require_count", "on_read_error"})


def _parse_callback_object(data: Mapping[str, Any], source_label: str) -> CallbackConfig:
    unknown = set(data.keys()) - _CALLBACK_KEYS
    if unknown:
        raise ValueError(f"Unknown callback config key(s) in {source_label}: {', '.join(sorted(unknown))}")
    return CallbackConfig(
        require_ports=data.get("require_ports", False),
        provide_count=data.get("provide_count", False),
        require_count=data.get("require_count", False),
        on_read_error=data.get("on_read_error", True),
    )


def load_callback_config_file(
    path: str | Path,
) -> tuple[CallbackConfig | None, dict[str, CallbackConfig] | None]:
    """Load a single-node or per-node callback configuration from a JSON file.

    A JSON object containing any of ``require_ports``, ``provide_count``,
    ``require_count``, or ``on_read_error`` (or an empty object ``{}``) is parsed as
    a shared :class:`~apx.generator.config.CallbackConfig`. Otherwise, each top-level
    key is treated as an APX node name mapping to that node's callback object.

    Args:
        path: Path to the JSON configuration file.

    Returns:
        ``(shared_config, None)`` for a single-node config or
        ``(None, per_node_map)`` for a per-node mapping.

    Raises:
        ValueError: If the JSON structure or field names are invalid.
    """
    cfg_path = Path(path)
    raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Callback config '{cfg_path}' must be a JSON object")
    if not raw or any(key in _CALLBACK_KEYS for key in raw):
        return _parse_callback_object(raw, str(cfg_path)), None
    per_node: dict[str, CallbackConfig] = {}
    for node_name, node_obj in raw.items():
        if not isinstance(node_obj, dict):
            raise ValueError(f"Callback entry for node '{node_name}' in '{cfg_path}' must be a JSON object")
        per_node[str(node_name)] = _parse_callback_object(node_obj, f"{cfg_path}[{node_name}]")
    return None, per_node


def build_arg_parser() -> argparse.ArgumentParser:
    """Create the ``argparse.ArgumentParser`` for ``apx-gen``."""
    parser = argparse.ArgumentParser(
        prog="apx-gen",
        description="Generate static C APX node headers and sources from APX/1.3 (.apx) files.",
    )
    parser.add_argument(
        "inputs",
        nargs="+",
        help="One or more input .apx node definition files.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        default=".",
        help="Base output directory (default: current directory).",
    )
    parser.add_argument(
        "--include-dir",
        default=None,
        help="Output directory for generated .h files (defaults to --output-dir).",
    )
    parser.add_argument(
        "--src-dir",
        default=None,
        help="Output directory for generated .c files (defaults to --output-dir).",
    )
    parser.add_argument(
        "--types-header",
        default=None,
        help="Custom or shared *_Types.h filename (for example RefNodes_Types.h).",
    )
    parser.add_argument(
        "--create-port-types",
        action="store_true",
        help="Synthesize <PortName>_t typedefs for inline scalar and string ports.",
    )
    parser.add_argument(
        "--omit-zero-init",
        action="store_true",
        help="Emit NULL instead of zero-filled init byte arrays in m_node_desc.",
    )
    parser.add_argument(
        "--no-version",
        action="store_true",
        help="Omit the py-apx version number from generated Doxygen file headers.",
    )
    parser.add_argument(
        "--dyn-bytes-style",
        choices=("struct", "pointer"),
        default="struct",
        help="C API style for top-level B[N*] dynamic byte arrays (default: struct).",
    )
    parser.add_argument(
        "--stack-buffer-limit",
        type=int,
        default=1024,
        help="Max scratch-buffer size on C stack in bytes; larger ports use calloc/malloc (0 = always stack).",
    )
    parser.add_argument(
        "--connection-count-api",
        choices=("per_port", "node_wide", "both", "none"),
        default="per_port",
        help="Which .cout/.cin connection-count query functions to emit (default: per_port).",
    )
    cbk_group = parser.add_mutually_exclusive_group()
    cbk_group.add_argument(
        "--all-callbacks",
        action="store_true",
        help="Enable per-port require data, .cout/.cin count, and read-error callbacks.",
    )
    cbk_group.add_argument(
        "--callbacks",
        default=None,
        help="Path to JSON callback configuration (single-node or per-node mapping).",
    )
    parser.add_argument(
        "--compress",
        action="store_true",
        help="Pre-compress canonical .apx definitions with zlib for ROM storage.",
    )
    parser.add_argument(
        "--sha256",
        action="store_true",
        help="Embed precomputed 32-byte SHA-256 definition digests in m_node_desc.",
    )
    parser.add_argument(
        "--sign-key",
        default=None,
        help="Path to PEM-encoded ECDSA P-256 private key for build-time definition signing.",
    )
    parser.add_argument(
        "--sort",
        action="store_true",
        help="Sort data types and ports alphabetically by name before generating.",
    )
    parser.add_argument(
        "--upgrade-v12",
        action="store_true",
        help="Silently auto-upgrade compatible APX/1.2 input files to APX/1.3.",
    )
    parser.add_argument(
        "-q",
        "--quiet",
        action="store_true",
        help="Suppress printing generated file paths to stdout.",
    )
    return parser


def _make_config(args: argparse.Namespace, callbacks: CallbackConfig | None) -> GeneratorConfig:
    dyn_style = cast(Literal["struct", "pointer"], args.dyn_bytes_style)
    cnt_api = cast(Literal["per_port", "node_wide", "both", "none"], args.connection_count_api)
    return GeneratorConfig(
        output_dir=args.output_dir,
        include_dir=args.include_dir,
        src_dir=args.src_dir,
        types_header_name=args.types_header,
        create_port_types=args.create_port_types,
        omit_zero_init_data=args.omit_zero_init,
        callbacks=callbacks,
        include_version=not args.no_version,
        dynamic_byte_array_style=dyn_style,
        stack_buffer_limit=args.stack_buffer_limit,
        connection_count_api=cnt_api,
        compress_definition=args.compress,
        embed_definition_sha256=args.sha256,
        sign_key_path=args.sign_key,
    )


def _generate_with_per_node_callbacks(
    args: argparse.Namespace,
    parsed_nodes: list[Any],
    per_node_cbks: dict[str, CallbackConfig],
) -> list[GeneratedFiles]:
    node_names = {node.name for node in parsed_nodes}
    unknown = set(per_node_cbks.keys()) - node_names
    if unknown:
        raise ValueError(f"Callback config references unknown node(s): {', '.join(sorted(unknown))}")

    base_cfg = _make_config(args, callbacks=None)
    results: list[GeneratedFiles] = []
    for node in parsed_nodes:
        node_cfg = _make_config(args, callbacks=per_node_cbks.get(node.name))
        results.append(NodeGenerator(node_cfg).generate(node))

    if args.types_header is not None:
        inc_dir = base_cfg.resolve_include_dir()
        shared_path = TypeHeaderGenerator.from_nodes(
            parsed_nodes, args.types_header, config=base_cfg
        ).write_file(inc_dir)
        results = [
            GeneratedFiles(
                types_header=shared_path,
                node_header=item.node_header,
                node_source=item.node_source,
                callback_header=item.callback_header,
            )
            for item in results
        ]
    return results


def _print_generated_paths(results: Sequence[GeneratedFiles]) -> None:
    printed: set[Path] = set()
    for item in results:
        for path in (item.types_header, item.node_header, item.callback_header, item.node_source):
            if path is not None and path not in printed:
                printed.add(path)
                print(path)


def main(argv: Sequence[str] | None = None) -> int:
    """Execute the ``apx-gen`` CLI and return a POSIX exit code."""
    arg_parser = build_arg_parser()
    args = arg_parser.parse_args(argv)

    try:
        shared_cbk: CallbackConfig | None = None
        per_node_cbks: dict[str, CallbackConfig] | None = None
        if args.all_callbacks:
            shared_cbk = CallbackConfig.all()
        elif args.callbacks is not None:
            shared_cbk, per_node_cbks = load_callback_config_file(args.callbacks)

        node_parser = NodeParser()
        parsed_nodes = []
        for input_path in args.inputs:
            text = Path(input_path).read_text(encoding="utf-8")
            parsed_nodes.append(
                node_parser.loads(text, auto_upgrade=args.upgrade_v12, sort=args.sort)
            )

        if per_node_cbks is not None:
            results = _generate_with_per_node_callbacks(args, parsed_nodes, per_node_cbks)
        else:
            cfg = _make_config(args, callbacks=shared_cbk)
            results = NodeGenerator(cfg).generate_nodes(parsed_nodes)

        if not args.quiet:
            _print_generated_paths(results)
        return 0
    except (OSError, ValueError, TypeError, NotImplementedError, ImportError) as exc:
        print(f"apx-gen: error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
