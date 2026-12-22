"""Configuration and C formatting helpers for APX static node code generation."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import cfile
import cfile.core

_C_FACTORY = cfile.CFactory()
_BANNER_LINE = "/" * 76


def make_capx_style() -> cfile.StyleOptions:
    """Create a :class:`cfile.StyleOptions` instance matching ``c-apx``'s ``.clang-format``.

    Returns:
        Formatting style configured for 2-space indentation, Allman braces
        (with attached ``case`` blocks), right-aligned pointers, east-``const``
        qualifier order (``uint8_t const *``), and ``# include`` nested
        preprocessor indentation.
    """
    wrapping = cfile.BraceWrapping(
        after_case_label=False,
        after_control_statement=True,
        after_enum=True,
        after_function=True,
        after_struct=True,
        after_union=True,
        after_extern_block=True,
        before_else=True,
        before_while=True,
        indent_braces=False,
        split_empty_funcion=True,
    )
    return cfile.StyleOptions(
        break_before_braces=cfile.BreakBeforeBraces.CUSTOM,
        indent_width=2,
        brace_wrapping=wrapping,
        pointer_alignment=cfile.Alignment.RIGHT,
        type_qualifier_order=["type", "const", "volatile"],
        indent_goto_labels=False,
        indent_pp_directives=cfile.PPDirectiveIndent.AFTER_HASH,
        pp_indent_width=1,
        designated_initializer_spaces=True,
    )


def make_file_header(filename: str, brief: str) -> cfile.core.BlockComment:
    """Create a Doxygen file-header banner comment for a generated C file.

    Args:
        filename: Basename of the generated header or source file.
        brief: One-line Doxygen ``\\brief`` summary.

    Returns:
        A banner :class:`cfile.core.BlockComment` element.
    """
    lines = [
        f"\\file      {filename}",
        f"\\brief     {brief}",
    ]
    return _C_FACTORY.block_comment(lines, width=77, line_start=" * ")


def make_section_banner(title: str) -> cfile.core.Sequence:
    """Create a standard 3-line ``c-apx`` ``//`` section divider banner.

    Args:
        title: Uppercase section title (for example ``"INCLUDES"``).

    Returns:
        A :class:`cfile.core.Sequence` containing the 3-line banner comment.
    """
    return _C_FACTORY.sequence([
        _C_FACTORY.line_comment(_BANNER_LINE, margin=0),
        _C_FACTORY.line_comment(title),
        _C_FACTORY.line_comment(_BANNER_LINE, margin=0),
    ])


@dataclass
class GeneratorConfig:
    """Configuration options for :class:`~apx.generator.node_generator.NodeGenerator`.

    Attributes:
        output_dir: Base output directory used when ``include_dir`` or
            ``src_dir`` is not set explicitly. Defaults to ``"."``.
        include_dir: Optional output directory for generated ``.h`` files.
            Defaults to ``output_dir``.
        src_dir: Optional output directory for generated ``.c`` files.
            Defaults to ``output_dir``.
        types_header_name: Optional custom filename for the generated signal
            types header. Defaults to ``"<NodeName>_Types.h"``.
        create_port_types: When ``True``, synthesize ``<PortName>_t``
            ``typedef`` declarations for ports that use inline primitive type
            signatures instead of referencing an explicit ``T"..."`` data type.
            Defaults to ``False`` (inline ports use standard C types directly,
            and ``<NodeName>_Types.h`` is omitted when no types or limit
            constants need to be emitted).
        omit_zero_init_data: When ``True`` and all initial port bytes for a
            direction are ``0x00``, emit ``NULL`` in ``m_node_desc`` instead of
            a zero-filled ROM array. Defaults to ``False``.
        style: ``cfile`` formatting style options. Defaults to
            :func:`make_capx_style`.
    """

    output_dir: str | Path = "."
    include_dir: str | Path | None = None
    src_dir: str | Path | None = None
    types_header_name: str | None = None
    create_port_types: bool = False
    omit_zero_init_data: bool = False
    style: cfile.StyleOptions = field(default_factory=make_capx_style)

    def resolve_include_dir(self) -> Path:
        """Return the effective directory path for generated ``.h`` files."""
        return Path(self.include_dir) if self.include_dir is not None else Path(self.output_dir)

    def resolve_src_dir(self) -> Path:
        """Return the effective directory path for generated ``.c`` files."""
        return Path(self.src_dir) if self.src_dir is not None else Path(self.output_dir)

    def resolve_types_header_name(self, node_name: str) -> str:
        """Return the effective ``*_Types.h`` filename for ``node_name``.

        Args:
            node_name: Name of the APX node being generated.

        Returns:
            Header filename ending in ``.h``.
        """
        if self.types_header_name is not None:
            return self.types_header_name
        return f"{node_name}_Types.h"


@dataclass(frozen=True)
class GeneratedFiles:
    """Filesystem paths written by :meth:`~apx.generator.node_generator.NodeGenerator.generate`.

    Attributes:
        types_header: Path to the generated ``<Name>_Types.h`` header, or
            ``None`` when no types or limit constants needed to be emitted.
        node_header: Path to the generated ``ApxNode_<Name>.h`` header.
        node_source: Path to the generated ``ApxNode_<Name>.c`` source file.
    """

    types_header: Path | None
    node_header: Path
    node_source: Path
