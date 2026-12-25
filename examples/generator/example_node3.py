#!/usr/bin/env python3
"""Generate static C files with split include/src layout and omitted types header (WarningLamp)."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the WarningLamp APX node."""
    node = apx.Node("WarningLamp")
    node.append(apx.ProvidePort("WarningActive", "b", "=0"))
    return node


def main() -> None:
    """Generate WarningLamp C and APX files into derived3/."""
    derived_dir = Path(__file__).resolve().parent / "derived3"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    derived_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    config = apx.GeneratorConfig(
        output_dir=derived_dir,
        include_dir=derived_dir / "include",
        src_dir=derived_dir / "src",
        omit_zero_init_data=True,
        include_version=False,
    )
    apx.NodeGenerator(config).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
