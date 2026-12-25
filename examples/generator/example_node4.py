#!/usr/bin/env python3
"""Generate static C files for SimpleClient with full per-port callbacks."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the SimpleClient APX node."""
    node = apx.Node("SimpleClient")
    node.append(apx.ProvidePort("IsVehicleMoving", "b", "=0"))
    node.append(apx.RequirePort("VehicleSpeed", "S", "=0"))
    return node


def main() -> None:
    """Generate SimpleClient C and APX files into derived4/."""
    derived_dir = Path(__file__).resolve().parent / "derived4"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    derived_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        create_port_types=True,
        callbacks=apx.CallbackConfig.all(),
        include_version=False,
    )
    apx.NodeGenerator(cfg).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
