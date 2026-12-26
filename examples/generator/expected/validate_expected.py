#!/usr/bin/env python3
"""Compare generator output with the checked-in snapshots.

Run ./validate_examples.sh from the repository root to regenerate the examples
and check their output. Run this Python script directly to check existing output
without regenerating it.
"""
from __future__ import annotations

from difflib import unified_diff
from pathlib import Path


def validate_directory(expected: Path, generated: Path) -> bool:
    """Compare all files under expected against generated and print a diff on mismatch."""
    for directory in (expected, generated):
        if not directory.is_dir():
            print(f"Missing directory: {directory}")
            return False

    expected_files = {path.relative_to(expected) for path in expected.rglob("*") if path.is_file()}
    generated_files = {path.relative_to(generated) for path in generated.rglob("*") if path.is_file()}
    matches = expected_files == generated_files

    for path in sorted(expected_files - generated_files):
        print(f"Missing output: {generated / path}")
    for path in sorted(generated_files - expected_files):
        print(f"Unexpected output: {generated / path}")
    for path in sorted(expected_files & generated_files):
        snapshot = (expected / path).read_bytes()
        output = (generated / path).read_bytes()
        if snapshot != output:
            matches = False
            print(f"Output differs: {generated / path}")
            diff = unified_diff(
                snapshot.decode("utf-8", errors="backslashreplace").split("\n"),
                output.decode("utf-8", errors="backslashreplace").split("\n"),
                fromfile=str(expected / path),
                tofile=str(generated / path),
                lineterm="",
            )
            for line in diff:
                print(line)

    if matches:
        print(f"{expected.name}: {len(expected_files)} files match")
    return matches


def main() -> int:
    """Validate all checked-in generator example snapshots against derived outputs."""
    expected_dir = Path(__file__).resolve().parent
    generator_dir = expected_dir.parent
    matches = True
    for number in range(1, 8):
        if not validate_directory(expected_dir / f"example_node{number}", generator_dir / f"derived{number}"):
            matches = False
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main())
