"""Signal type header generator (``<Name>_Types.h``) backed by ``autosar.model`` and ``cfile``."""
from __future__ import annotations

from collections.abc import Sequence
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
    LengthMacro,
    LimitMacros,
    NodeInput,
    ResolvedStaticNode,
    ResolvedTypesModel,
    ValueTableConstant,
    build_shared_types_model,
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


def _struct_tag_for(symbol_name: str) -> str:
    base = symbol_name[:-2] if len(symbol_name) > 2 and symbol_name.endswith(("_t", "_T")) else symbol_name
    return f"{base}_tag"


def _c_type_name_of(dt: ar_model_elem.DataType) -> str:
    if isinstance(dt, ar_model_elem.ScalarType):
        assert dt.base_type.native_declaration is not None
        return dt.base_type.native_declaration
    if isinstance(dt, ar_model_elem.RefType):
        return dt.impl_type.symbol_name if dt.impl_type is not None else dt.symbol_name
    if isinstance(dt, ar_model_elem.ImplementationType):
        return dt.symbol_name
    raise TypeError(f"Unsupported autosar.model DataType: {type(dt).__name__}")


class TypeHeaderGenerator:
    """Generates ``*_Types.h`` headers from a :class:`~apx.generator.type_model.ResolvedStaticNode`
    or merged :class:`~apx.generator.type_model.ResolvedTypesModel`.

    Args:
        source: Resolved static node or shared types model containing ``autosar.model`` types and limits.
        config: Optional :class:`~apx.generator.config.GeneratorConfig`.
        filename: Optional explicit header filename override (required when ``source`` is a
            :class:`~apx.generator.type_model.ResolvedTypesModel` and ``config.types_header_name`` is ``None``).
    """

    def __init__(
        self,
        source: ResolvedStaticNode | ResolvedTypesModel,
        config: GeneratorConfig | None = None,
        *,
        filename: str | None = None,
    ) -> None:
        self._config = config if config is not None else GeneratorConfig(style=make_capx_style())
        if isinstance(source, ResolvedStaticNode):
            self._types = source.as_types_model()
            self._filename = filename if filename is not None else self._config.resolve_types_header_name(source.name)
        else:
            self._types = source
            resolved_name = filename if filename is not None else self._config.types_header_name
            if resolved_name is None:
                raise ValueError("filename or config.types_header_name is required for a shared ResolvedTypesModel")
            self._filename = resolved_name
        self._writer = cfile.Writer(self._config.style)

    @classmethod
    def from_nodes(
        cls,
        nodes: Sequence[ResolvedStaticNode | NodeInput],
        filename: str,
        config: GeneratorConfig | None = None,
    ) -> TypeHeaderGenerator:
        """Create a :class:`TypeHeaderGenerator` for a shared types header spanning multiple nodes.

        Args:
            nodes: Sequence of resolved or raw APX nodes.
            filename: Output header filename (for example ``"RefNodes_Types.h"``).
            config: Optional :class:`~apx.generator.config.GeneratorConfig`.

        Returns:
            Configured :class:`TypeHeaderGenerator` backed by a deduplicated
            :class:`~apx.generator.type_model.ResolvedTypesModel`.
        """
        cfg = config if config is not None else GeneratorConfig(style=make_capx_style())
        merged = build_shared_types_model(
            nodes,
            create_port_types=cfg.create_port_types,
            dynamic_byte_array_style=cfg.dynamic_byte_array_style,
        )
        return cls(merged, config=cfg, filename=filename)

    @property
    def filename(self) -> str:
        """Return the configured ``*_Types.h`` header filename."""
        return self._filename

    def build_sequence(self) -> cfile.core.Sequence:
        """Construct the complete ``cfile`` AST sequence for ``*_Types.h``.

        Returns:
            A :class:`cfile.core.Sequence` ready to render to string or disk.
        """
        guard = make_include_guard(self.filename)
        includes = _C.sequence()
        includes.extend(make_section_banner("INCLUDES"))
        if self._types.uses_stdbool:
            includes.append(_C.include_directive("stdbool.h", sys=True))
        if self._types.uses_stdint:
            includes.append(_C.include_directive("stdint.h", sys=True))

        body = _C.sequence()
        body.extend(make_section_banner("PUBLIC CONSTANTS AND DATA TYPES"))

        ordered_types = self._types.impl_model.get_ordered_implementation_types()
        declared_names = {dt.symbol_name for dt in ordered_types}

        lengths_before: dict[str, list[LengthMacro]] = {}
        standalone_lengths: list[LengthMacro] = []
        for lm in self._types.length_macros:
            if lm.owner_type is not None and lm.owner_type in declared_names:
                lengths_before.setdefault(lm.owner_type, []).append(lm)
            else:
                standalone_lengths.append(lm)

        limits_before: dict[str, list[LimitMacros]] = {}
        limits_after: dict[str, list[LimitMacros]] = {}
        standalone_limits: list[LimitMacros] = []
        for lim in self._types.limit_macros:
            if lim.owner_type is not None and lim.owner_type in declared_names:
                limits_before.setdefault(lim.owner_type, []).append(lim)
            elif lim.cast_type in declared_names:
                limits_after.setdefault(lim.cast_type, []).append(lim)
            else:
                standalone_limits.append(lim)

        vt_by_type: dict[str, list[ValueTableConstant]] = {}
        standalone_vt: list[ValueTableConstant] = []
        for vt in self._types.value_table_constants:
            if vt.cast_type in declared_names:
                vt_by_type.setdefault(vt.cast_type, []).append(vt)
            else:
                standalone_vt.append(vt)

        emitted_any = False
        for dt in ordered_types:
            if emitted_any:
                body.append(_C.blank())
            for lm in lengths_before.get(dt.symbol_name, ()):
                self._append_length_define(body, lm)
            for lim in limits_before.get(dt.symbol_name, ()):
                self._append_limit_defines(body, lim)

            self._append_type_declaration(body, dt)

            for lim in limits_after.get(dt.symbol_name, ()):
                self._append_limit_defines(body, lim)
            for vt in vt_by_type.get(dt.symbol_name, ()):
                self._append_vt_define(body, vt)
            emitted_any = True

        for lm in standalone_lengths:
            if emitted_any:
                body.append(_C.blank())
            self._append_length_define(body, lm)
            emitted_any = True

        for lim in standalone_limits:
            if emitted_any:
                body.append(_C.blank())
            self._append_limit_defines(body, lim)
            emitted_any = True

        for vt in standalone_vt:
            if emitted_any:
                body.append(_C.blank())
            self._append_vt_define(body, vt)
            emitted_any = True

        doc = _C.sequence([
            make_file_header(
                self.filename,
                f"Signal type definitions for {self._types.title}",
                include_version=self._config.include_version,
            ),
        ])
        doc.extend(_C.header_guard(guard, body, extern_c=True, includes=includes))
        return doc

    def _append_type_declaration(
        self,
        body: cfile.core.Sequence,
        dt: ar_model_elem.DataType,
    ) -> None:
        if isinstance(dt, ar_model_elem.ScalarType):
            native_decl = dt.base_type.native_declaration
            assert native_decl is not None
            body.append(_C.typedef_statement(dt.symbol_name, native_decl))
        elif isinstance(dt, ar_model_elem.ArrayType):
            leaf = dt.leaf_element.data_type if dt.leaf_element is not None else None
            assert leaf is not None
            elem_c_type = _c_type_name_of(leaf)
            dims = dt.c_dimensions if dt.c_dimensions else list(dt.dimensions)
            body.append(_C.typedef_statement(dt.symbol_name, elem_c_type, array=dims))
        elif isinstance(dt, ar_model_elem.RecordType):
            members = []
            for el in dt.sub_elements:
                assert el.name is not None
                sub_dt = el.data_type
                assert sub_dt is not None
                if isinstance(sub_dt, ar_model_elem.ArrayType):
                    leaf = sub_dt.leaf_element.data_type if sub_dt.leaf_element is not None else None
                    assert leaf is not None
                    dims = sub_dt.c_dimensions if sub_dt.c_dimensions else list(sub_dt.dimensions)
                    members.append(_C.struct_member(el.name, _c_type_name_of(leaf), array=dims))
                else:
                    members.append(_C.struct_member(el.name, _c_type_name_of(sub_dt)))
            st = _C.struct(_struct_tag_for(dt.symbol_name), members=members)
            body.append(_C.typedef_statement(dt.symbol_name, _C.declaration(st)))
        else:
            raise NotImplementedError(f"Type element '{type(dt).__name__}' is not yet supported in py-apx")

    def _append_length_define(
        self,
        body: cfile.core.Sequence,
        lm: LengthMacro,
    ) -> None:
        if lm.cast_type is not None:
            body.append(_C.define_directive(lm.macro_name, f"(({lm.cast_type}){lm.value}u)"))
        else:
            body.append(_C.define_directive(lm.macro_name, f"{lm.value}u"))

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

    def _append_vt_define(
        self,
        body: cfile.core.Sequence,
        vt: ValueTableConstant,
    ) -> None:
        val = vt.enum_literal.value
        assert isinstance(val, int)
        lit = format_c_integer_literal(val, vt.wire_spec)
        body.append(_C.define_directive(vt.macro_name, f"(({vt.cast_type}){lit})"))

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
