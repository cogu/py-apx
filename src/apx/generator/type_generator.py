"""Signal type header generator (``<Name>_Types.h``) backed by ``autosar.model`` and ``cfile``."""
from __future__ import annotations

from pathlib import Path
import re
import autosar.model.element as ar_model_elem
import cfile
import cfile.core
from apx.generator.config import (
    GeneratorConfig,
    make_capx_style,
    make_file_header,
    make_section_banner,
)
from apx.generator.type_model import (
    LimitMacros,
    ResolvedStaticNode,
    format_c_integer_literal,
)

_C = cfile.CFactory()
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9_]")


def make_include_guard(filename: str) -> str:
    """Convert a header filename (such as ``TempSensor_Types.h``) into an uppercase include guard macro.

    Args:
        filename: Header filename.

    Returns:
        Uppercase C preprocessor guard identifier (for example ``TEMPSENSOR_TYPES_H``).
    """
    return _NON_IDENT_RE.sub("_", filename).upper()


class TypeHeaderGenerator:
    """Generates ``<Name>_Types.h`` headers from a :class:`~apx.generator.type_model.ResolvedStaticNode`.

    Args:
        resolved_node: Resolved static node model containing ``autosar.model`` types and limits.
        config: Optional :class:`~apx.generator.config.GeneratorConfig`.
    """

    def __init__(
        self,
        resolved_node: ResolvedStaticNode,
        config: GeneratorConfig | None = None,
    ) -> None:
        self._node = resolved_node
        self._config = config if config is not None else GeneratorConfig(style=make_capx_style())
        self._writer = cfile.Writer(self._config.style)

    @property
    def filename(self) -> str:
        """Return the configured ``*_Types.h`` header filename."""
        return self._config.resolve_types_header_name(self._node.name)

    def build_sequence(self) -> cfile.core.Sequence:
        """Construct the complete ``cfile`` AST sequence for ``<Name>_Types.h``.

        Returns:
            A :class:`cfile.core.Sequence` ready to render to string or disk.
        """
        guard = make_include_guard(self.filename)
        includes = _C.sequence()
        includes.extend(make_section_banner("INCLUDES"))
        if self._node.uses_stdbool:
            includes.append(_C.include_directive("stdbool.h", sys=True))
        if self._node.uses_stdint:
            includes.append(_C.include_directive("stdint.h", sys=True))

        body = _C.sequence()
        body.extend(make_section_banner("PUBLIC CONSTANTS AND DATA TYPES"))

        ordered_types = self._node.impl_model.get_ordered_implementation_types()
        declared_names = {dt.symbol_name for dt in ordered_types}
        limits_by_type: dict[str, list[LimitMacros]] = {}
        standalone_limits: list[LimitMacros] = []
        for lim in self._node.limit_macros:
            if lim.cast_type in declared_names:
                limits_by_type.setdefault(lim.cast_type, []).append(lim)
            else:
                standalone_limits.append(lim)

        emitted_any = False
        for dt in ordered_types:
            if emitted_any:
                body.append(_C.blank())
            if isinstance(dt, ar_model_elem.ScalarType):
                native_decl = dt.base_type.native_declaration
                assert native_decl is not None
                body.append(_C.typedef_statement(dt.symbol_name, native_decl))
                for lim in limits_by_type.get(dt.symbol_name, ()):
                    self._append_limit_defines(body, lim)
                emitted_any = True
            else:
                raise NotImplementedError(f"Type element '{type(dt).__name__}' is not yet supported in py-apx")

        for lim in standalone_limits:
            if emitted_any:
                body.append(_C.blank())
            self._append_limit_defines(body, lim)
            emitted_any = True

        doc = _C.sequence([
            make_file_header(
                self.filename,
                f"Signal type definitions for static node {self._node.name}",
            ),
        ])
        doc.extend(_C.header_guard(guard, body, extern_c=True, includes=includes))
        return doc

    def _append_limit_defines(
        self,
        body: cfile.core.Sequence,
        limits: LimitMacros,
    ) -> None:
        lower_val = limits.range_constant.lower_limit
        upper_val = limits.range_constant.upper_limit
        assert isinstance(lower_val, int) and isinstance(upper_val, int)
        lower_lit = format_c_integer_literal(lower_val, limits.wire_spec)
        upper_lit = format_c_integer_literal(upper_val, limits.wire_spec)
        body.append(_C.define_directive(limits.lower_macro, f"(({limits.cast_type}){lower_lit})"))
        body.append(_C.define_directive(limits.upper_macro, f"(({limits.cast_type}){upper_lit})"))

    def write_str(self) -> str:
        """Render ``<Name>_Types.h`` as a formatted C header string (with trailing newline)."""
        return self._writer.write_str(self.build_sequence(), trim_end=False)

    def write_file(self, dest_dir: str | Path | None = None) -> Path:
        """Write ``<Name>_Types.h`` to ``dest_dir`` (or configured ``include_dir``).

        Args:
            dest_dir: Optional directory override.

        Returns:
            Path to the written header file.
        """
        target_dir = Path(dest_dir) if dest_dir is not None else self._config.resolve_include_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / self.filename
        self._writer.write_file(self.build_sequence(), str(out_path))
        return out_path
