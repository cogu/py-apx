#!/usr/bin/env python3
"""Generate static C files for a single provide-port node (TempSensor)."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the TempSensor APX node."""
    node = apx.Node("TempSensor")
    node.append(apx.DataType("AmbientTemp_t", "c(-40,125)"))
    node.append(apx.ProvidePort("AmbientTemp", 'T["AmbientTemp_t"]', "=20"))
    return node


def main() -> None:
    """Generate TempSensor C and APX files into derived1/."""
    derived_dir = Path(__file__).resolve().parent / "derived1"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    derived_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    apx.NodeGenerator(apx.GeneratorConfig(output_dir=derived_dir, include_version=False)).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
