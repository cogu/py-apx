#!/usr/bin/env python3
"""Upgrade legacy APX/1.2 definition files to APX/1.3."""
import argparse
from pathlib import Path
import sys

# Ensure local src is on python path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from apx.exception import ParseError, VersionError  # noqa: E402
from apx.parser import inspect_v12_text  # noqa: E402
from apx.writer import upgrade_v12_text  # noqa: E402


def main() -> None:
    """CLI entry point for checking or upgrading APX/1.2 files to APX/1.3."""
    arg_parser = argparse.ArgumentParser(
        description="Inspect or upgrade legacy APX/1.2 files to APX/1.3."
    )
    arg_parser.add_argument(
        "input_file",
        nargs="?",
        default="-",
        help="Path to input file (.apx) or '-' for stdin (default: '-')",
    )
    arg_parser.add_argument(
        "-o",
        "--output",
        dest="output_file",
        default=None,
        help="Output file path (default: stdout for stdin, or overwrite input file)",
    )
    arg_parser.add_argument(
        "--check",
        action="store_true",
        help="Inspect only and print migration report without modifying files",
    )
    arg_parser.add_argument(
        "--compact",
        action="store_true",
        help="Emit compact index-based type references in upgraded APX/1.3 output",
    )
    args = arg_parser.parse_args()

    if args.input_file == "-":
        if sys.stdin.isatty():
            arg_parser.print_help()
            sys.exit(1)
        text = sys.stdin.read()
    else:
        text = Path(args.input_file).read_text(encoding="utf-8")

    try:
        if args.check:
            report = inspect_v12_text(text)
            print(report.format_message())
            sys.exit(0 if (not report.is_v12 or report.can_auto_upgrade) else 1)

        upgraded, _report = upgrade_v12_text(text, compact=args.compact)
    except (ParseError, VersionError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    if args.output_file == "-" or (args.output_file is None and args.input_file == "-"):
        sys.stdout.write(upgraded)
    else:
        out_path = args.output_file if args.output_file is not None else args.input_file
        Path(out_path).write_text(upgraded, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
