#!/usr/bin/env python3
"""Generate static C files for a multi-port node with ValueTable and mixed callbacks."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the DriveController APX node."""
    node = apx.Node("DriveController")
    node.append(apx.DataType("GearMode_t", "C(0,3)", 'VT("Park","Reverse","Neutral","Drive")'))
    node.append(apx.DataType("AmbientTemp_t", "c(-40,125)"))
    node.append(apx.ProvidePort("GearMode", 'T["GearMode_t"]', "=0"))
    node.append(apx.ProvidePort("IsVehicleMoving", "b", "=0"))
    node.append(apx.RequirePort("AmbientTemp", 'T["AmbientTemp_t"]', "=20"))
    node.append(apx.RequirePort("OdometerKm", "L(0,1000000)", "=0"))
    node.append(apx.RequirePort("VehicleSpeed", "S", "=0"))
    return node


def main() -> None:
    """Generate DriveController C and APX files into derived5/."""
    derived_dir = Path(__file__).resolve().parent / "derived5"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    derived_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        callbacks=apx.CallbackConfig(
            require_ports=["AmbientTemp", "VehicleSpeed"],
            provide_count=True,
            require_count="*",
            on_read_error=True,
        ),
        include_version=False,
    )
    apx.NodeGenerator(cfg).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
