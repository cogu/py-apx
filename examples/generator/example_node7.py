#!/usr/bin/env python3
"""Generate static C files for DynBytes with 1/2/4-byte dynamic byte arrays and zero-copy callbacks."""
from __future__ import annotations

from pathlib import Path
import shutil

import apx


def build_node() -> apx.Node:
    """Construct the DynBytes APX node."""
    node = apx.Node("DynBytes")
    node.append(apx.DataType("SmallBytes_t", "B[128*]"))
    node.append(apx.DataType("UdsPayload_t", "B[4095*]"))
    node.append(apx.DataType("LargeBytes_t", "B[68000*]"))
    node.append(apx.ProvidePort("SmallRsp", 'T["SmallBytes_t"]', "={}"))
    node.append(apx.ProvidePort("UdsRsp", 'T["UdsPayload_t"]', "={}"))
    node.append(apx.ProvidePort("LargeRsp", 'T["LargeBytes_t"]', "={}"))
    node.append(apx.RequirePort("SmallRqst", 'T["SmallBytes_t"]', "={}"))
    node.append(apx.RequirePort("UdsRqst", 'T["UdsPayload_t"]', "={}"))
    node.append(apx.RequirePort("LargeRqst", 'T["LargeBytes_t"]', "={}"))
    return node


def main() -> None:
    """Generate DynBytes C and APX files into derived7/."""
    derived_dir = Path(__file__).resolve().parent / "derived7"
    if derived_dir.exists():
        shutil.rmtree(derived_dir)
    inc_dir = derived_dir / "include"
    src_dir = derived_dir / "src"
    inc_dir.mkdir(parents=True, exist_ok=True)
    src_dir.mkdir(parents=True, exist_ok=True)

    node = build_node()
    cfg = apx.GeneratorConfig(
        output_dir=derived_dir,
        include_dir=inc_dir,
        src_dir=src_dir,
        dynamic_byte_array_style="pointer",
        omit_zero_init_data=True,
        stack_buffer_limit=1024,
        connection_count_api="node_wide",
        callbacks=apx.CallbackConfig(
            require_ports=True,
            provide_count="*",
            require_count="*",
            on_read_error=True,
        ),
        include_version=False,
    )
    apx.NodeGenerator(cfg).generate(node)
    apx.Writer().write_file(node, str(derived_dir / f"{node.name}.apx"))


if __name__ == "__main__":
    main()
