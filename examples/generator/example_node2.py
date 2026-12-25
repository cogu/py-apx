#!/usr/bin/env python3
"""Generate static C files for a single require-port node (SpeedDisplay)."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the SpeedDisplay APX node."""
    node = apx.Node("SpeedDisplay")
    node.append(apx.RequirePort("EngineRpm", "S(0,20000)", "=800"))
    return node


def main() -> None:
    """Generate SpeedDisplay C and APX files into derived2/."""
    derived_dir = Path(__file__).resolve().parent / "derived2"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    derived_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    apx.NodeGenerator(apx.GeneratorConfig(output_dir=derived_dir, include_version=False)).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
