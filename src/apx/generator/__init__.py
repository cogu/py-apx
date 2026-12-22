"""Static C APX node code generator package."""
from apx.generator.config import (
    GeneratedFiles,
    GeneratorConfig,
    make_capx_style,
    make_file_header,
    make_section_banner,
)
from apx.generator.node_generator import NodeGenerator
from apx.generator.type_generator import TypeHeaderGenerator, make_include_guard
from apx.generator.type_model import (
    LimitMacros,
    ResolvedScalarPort,
    ResolvedStaticNode,
    ScalarWireSpec,
    build_static_node_model,
    format_c_integer_literal,
)

__all__ = [
    "GeneratedFiles",
    "GeneratorConfig",
    "LimitMacros",
    "NodeGenerator",
    "ResolvedScalarPort",
    "ResolvedStaticNode",
    "ScalarWireSpec",
    "TypeHeaderGenerator",
    "build_static_node_model",
    "format_c_integer_literal",
    "make_capx_style",
    "make_file_header",
    "make_include_guard",
    "make_section_banner",
]
