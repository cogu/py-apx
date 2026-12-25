"""Semantic bridge from finalized APX nodes to ``autosar.model`` C types and wire metadata."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
from autosar.model import EnumLiteral, ImplementationModel, RangeConstant
import autosar.model.element as ar_model_elem
import apx.base as apx_base
import apx.model as apx_model
from apx.parser.node import NodeParser
from apx.runtime.node_instance import NodeInstance, PortInstance

NodeInput = apx_model.Node | apx_base.Node | NodeInstance | str
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9_]")


@dataclass(frozen=True)
class ScalarWireSpec:
    """C type, natural bounds, and ``pack.h`` serialization metadata for an APX scalar type code.

    Attributes:
        c_type: Standard C type identifier (``uint8_t``, ``int16_t``, ``bool``, etc.).
        wire_size: Packed wire size in bytes (1, 2, 4, or 8).
        is_signed: ``True`` for two's-complement signed integer types.
        type_min: Minimum representable integer value, or ``None`` for ``bool``.
        type_max: Maximum representable integer value, or ``None`` for ``bool``.
        pack_fn: ``pack.h`` pack macro name, or ``None`` when direct byte assignment is used.
        unpack_fn: ``pack.h`` unpack macro name, or ``None`` when direct byte read is used.
    """

    c_type: str
    wire_size: int
    is_signed: bool
    type_min: int | None
    type_max: int | None
    pack_fn: str | None
    unpack_fn: str | None


_SCALAR_WIRE_SPECS: dict[apx_base.TypeCode, ScalarWireSpec] = {
    apx_base.TypeCode.INT8: ScalarWireSpec("int8_t", 1, True, -128, 127, "cutil_pack_i8", "cutil_unpack_i8"),
    apx_base.TypeCode.UINT8: ScalarWireSpec("uint8_t", 1, False, 0, 255, None, None),
    apx_base.TypeCode.INT16: ScalarWireSpec(
        "int16_t", 2, True, -32768, 32767, "cutil_pack_i16_le", "cutil_unpack_i16_le"
    ),
    apx_base.TypeCode.UINT16: ScalarWireSpec(
        "uint16_t", 2, False, 0, 65535, "cutil_pack_u16_le", "cutil_unpack_u16_le"
    ),
    apx_base.TypeCode.INT32: ScalarWireSpec(
        "int32_t", 4, True, -2147483648, 2147483647, "cutil_pack_i32_le", "cutil_unpack_i32_le"
    ),
    apx_base.TypeCode.UINT32: ScalarWireSpec(
        "uint32_t", 4, False, 0, 4294967295, "cutil_pack_u32_le", "cutil_unpack_u32_le"
    ),
    apx_base.TypeCode.INT64: ScalarWireSpec(
        "int64_t",
        8,
        True,
        -9223372036854775808,
        9223372036854775807,
        "cutil_pack_i64_le",
        "cutil_unpack_i64_le",
    ),
    apx_base.TypeCode.UINT64: ScalarWireSpec(
        "uint64_t",
        8,
        False,
        0,
        18446744073709551615,
        "cutil_pack_u64_le",
        "cutil_unpack_u64_le",
    ),
    apx_base.TypeCode.BOOL: ScalarWireSpec("bool", 1, False, None, None, None, None),
    apx_base.TypeCode.BYTE: ScalarWireSpec("uint8_t", 1, False, 0, 255, None, None),
}


@dataclass(frozen=True)
class LimitMacros:
    """C range-limit macro metadata and active runtime check flags for a bounded scalar.

    Attributes:
        cast_type: C type name used inside the cast expression ``((<cast_type>)...)``.
        lower_macro: Macro identifier for the lower bound (for example ``EngineRpm_LOWER_LIMIT``).
        upper_macro: Macro identifier for the upper bound (for example ``EngineRpm_UPPER_LIMIT``).
        range_constant: Backing :class:`autosar.model.RangeConstant` holding numeric bounds and suffix.
        wire_spec: Scalar C wire metadata used to format the limit literal.
        check_lower: ``True`` when values strictly below ``lower_limit`` are representable in C.
        check_upper: ``True`` when values strictly above ``upper_limit`` are representable in C.
    """

    cast_type: str
    lower_macro: str
    upper_macro: str
    range_constant: RangeConstant
    wire_spec: ScalarWireSpec
    check_lower: bool
    check_upper: bool

    @property
    def needs_runtime_check(self) -> bool:
        """Return ``True`` if at least one bound requires a runtime C comparison."""
        return self.check_lower or self.check_upper


@dataclass(frozen=True)
class ValueTableConstant:
    """C preprocessor constant derived from an APX ``VT(...)`` value-table entry.

    Attributes:
        cast_type: C typedef name used inside ``((<cast_type>)...)``.
        macro_name: C macro identifier (for example ``GEARMODE_PARK`` or ``OnOff_Off``).
        enum_literal: Backing :class:`autosar.model.EnumLiteral` holding label, value, and suffix.
        wire_spec: Scalar C wire metadata used to format the integer literal.
    """

    cast_type: str
    macro_name: str
    enum_literal: EnumLiteral
    wire_spec: ScalarWireSpec


@dataclass(frozen=True)
class ResolvedScalarPort:
    """Resolved code-generation metadata for a single scalar provide or require port.

    Attributes:
        port_instance: Compiled :class:`~apx.runtime.node_instance.PortInstance` with offset and size.
        c_type_name: C typedef name representing this port's signal value.
        wire_spec: Underlying C scalar wire layout and ``pack.h`` helper metadata.
        limits: Optional :class:`LimitMacros` when ``(min, max)`` bounds apply to this port.
    """

    port_instance: PortInstance
    c_type_name: str
    wire_spec: ScalarWireSpec
    limits: LimitMacros | None = None

    @property
    def name(self) -> str:
        """Return the APX port name."""
        return self.port_instance.name

    @property
    def port_id(self) -> int:
        """Return the zero-based direction-local integer port ID."""
        return self.port_instance.port_id

    @property
    def is_provide(self) -> bool:
        """Return ``True`` if this is a provide port."""
        return self.port_instance.is_provide


@dataclass(frozen=True)
class ResolvedTypesModel:
    """Merged C type, range-limit, and value-table declarations for a ``*_Types.h`` header.

    Attributes:
        title: Descriptive header target label (for example ``"static node TempSensor"``).
        impl_model: Populated XML-free :class:`autosar.model.ImplementationModel` holding C types.
        limit_macros: Ordered tuple of deduplicated :class:`LimitMacros`.
        value_table_constants: Ordered tuple of deduplicated :class:`ValueTableConstant` entries.
        uses_stdbool: ``True`` if ``<stdbool.h>`` is required.
        uses_stdint: ``True`` if ``<stdint.h>`` is required.
    """

    title: str
    impl_model: ImplementationModel
    limit_macros: tuple[LimitMacros, ...]
    value_table_constants: tuple[ValueTableConstant, ...]
    uses_stdbool: bool
    uses_stdint: bool

    @property
    def has_content(self) -> bool:
        """Return ``True`` if this types model has at least one typedef or macro to emit."""
        return bool(
            self.impl_model.get_ordered_implementation_types()
            or self.limit_macros
            or self.value_table_constants
        )


@dataclass(frozen=True)
class ResolvedStaticNode:
    """Complete resolved representation of a static APX node ready for C emission.

    Attributes:
        node_instance: Compiled :class:`~apx.runtime.node_instance.NodeInstance` (providing
            canonical ``APX/1.3`` definition text and VM-serialized init buffers).
        types_model: Resolved :class:`ResolvedTypesModel` containing C types, limits, and value tables.
        provide_ports: Ordered tuple of resolved provide ports.
        require_ports: Ordered tuple of resolved require ports.
    """

    node_instance: NodeInstance
    types_model: ResolvedTypesModel
    provide_ports: tuple[ResolvedScalarPort, ...]
    require_ports: tuple[ResolvedScalarPort, ...]

    @property
    def name(self) -> str:
        """Return the APX node name."""
        return self.node_instance.name

    @property
    def impl_model(self) -> ImplementationModel:
        """Return the populated XML-free :class:`autosar.model.ImplementationModel`."""
        return self.types_model.impl_model

    @property
    def limit_macros(self) -> tuple[LimitMacros, ...]:
        """Return ordered :class:`LimitMacros` for this node."""
        return self.types_model.limit_macros

    @property
    def value_table_constants(self) -> tuple[ValueTableConstant, ...]:
        """Return ordered :class:`ValueTableConstant` entries for this node."""
        return self.types_model.value_table_constants

    @property
    def uses_stdbool(self) -> bool:
        """Return ``True`` if ``<stdbool.h>`` is required by ``<Name>_Types.h``."""
        return self.types_model.uses_stdbool

    @property
    def uses_stdint(self) -> bool:
        """Return ``True`` if ``<stdint.h>`` is required by ``<Name>_Types.h``."""
        return self.types_model.uses_stdint

    @property
    def has_types_header(self) -> bool:
        """Return ``True`` if ``<Name>_Types.h`` has types, limits, or value-table macros to emit."""
        return self.types_model.has_content

    @property
    def node_header_uses_stdint(self) -> bool:
        """Return ``True`` if ``ApxNode_<Name>.h`` directly uses ``<stdint.h>`` types in prototypes."""
        return any(
            port.c_type_name == port.wire_spec.c_type and port.wire_spec.c_type != "bool"
            for port in (*self.provide_ports, *self.require_ports)
        )

    def as_types_model(self) -> ResolvedTypesModel:
        """Return the :class:`ResolvedTypesModel` view of this node's signal types and constants."""
        return self.types_model


def format_c_integer_literal(value: int, wire_spec: ScalarWireSpec) -> str:
    """Format an integer constant as a warning-free C integer literal.

    Handles ``INT32_MIN`` and ``INT64_MIN`` using ``(-MAX - 1)`` expressions so C
    compilers never treat the magnitude as an overflowing signed decimal literal.

    Args:
        value: Integer constant value.
        wire_spec: Scalar C type metadata.

    Returns:
        Formatted C integer literal string.
    """
    if not wire_spec.is_signed:
        suffix = "ULL" if wire_spec.wire_size == 8 else "u"
        return f"{value}{suffix}"
    if wire_spec.wire_size == 8:
        if value == -9223372036854775808:
            return "(-9223372036854775807LL - 1LL)"
        return f"{value}LL"
    if wire_spec.wire_size == 4 and value == -2147483648:
        return "(-2147483647 - 1)"
    return str(value)


def _finalize_model_node(
    node: apx_model.Node | apx_base.Node | str,
) -> apx_model.Node:
    if isinstance(node, str):
        model_node = NodeParser().loads(node)
    elif isinstance(node, apx_base.Node):
        model_node = NodeParser().from_base_node(node)
    elif isinstance(node, apx_model.Node):
        model_node = node
    else:
        raise TypeError(
            f"Expected str, apx.base.Node, apx.model.Node, or NodeInstance, got {type(node).__name__}"
        )
    if not model_node.is_finalized:
        rc = model_node.finalize()
        if rc != apx_base.NO_ERROR:
            raise ValueError(f"Failed to finalize node '{model_node.name}': {rc.name}")
    return model_node


def _validate_limit_bounds(
    prefix_name: str,
    lower_limit: int,
    upper_limit: int,
    wire_spec: ScalarWireSpec,
) -> None:
    if wire_spec.type_min is None or wire_spec.type_max is None:
        raise ValueError(f"Range limits are not supported on C type '{wire_spec.c_type}'")
    if lower_limit > upper_limit:
        raise ValueError(
            f"Invalid range limits ({lower_limit}, {upper_limit}) on '{prefix_name}': lower > upper"
        )
    if lower_limit < wire_spec.type_min or upper_limit > wire_spec.type_max:
        raise ValueError(
            f"Range limits ({lower_limit}, {upper_limit}) exceed '{wire_spec.c_type}' bounds "
            f"[{wire_spec.type_min}, {wire_spec.type_max}]"
        )


def _validate_scalar_port(model_port: apx_model.Port) -> ScalarWireSpec:
    if model_port.queue_len > 0:
        raise NotImplementedError(
            f"Port '{model_port.name}': queued ports (Q[n]) are not yet supported in py-apx"
        )
    eff = model_port.effective_element
    if eff is None:
        raise ValueError(f"Port '{model_port.name}' is missing its finalized effective DataElement")
    if eff.is_array or eff.is_dynamic_array or eff.type_code == apx_base.TypeCode.RECORD:
        raise NotImplementedError(
            f"Port '{model_port.name}': arrays, strings, and records are not yet supported in py-apx"
        )
    if eff.has_string_type_code:
        raise NotImplementedError(
            f"Port '{model_port.name}': character/string types ('a'/'A') are not yet supported in py-apx"
        )
    spec = _SCALAR_WIRE_SPECS.get(eff.type_code)
    if spec is None:
        raise NotImplementedError(
            f"Port '{model_port.name}': type code '{eff.type_code.name}' is not yet supported in py-apx"
        )
    ref_dt = _follow_referenced_datatype(model_port.data_element)
    if ref_dt is not None and ref_dt.data_element is not None and ref_dt.data_element.has_limits:
        dt_el = ref_dt.data_element
        if dt_el.lower_limit is not None and dt_el.upper_limit is not None:
            _validate_limit_bounds(ref_dt.name, dt_el.lower_limit, dt_el.upper_limit, spec)
    if eff.has_limits and eff.lower_limit is not None and eff.upper_limit is not None:
        _validate_limit_bounds(model_port.name, eff.lower_limit, eff.upper_limit, spec)
    return spec


def _prepare_validated_node_instance(node: NodeInput) -> NodeInstance:
    model_node = node.model_node if isinstance(node, NodeInstance) else _finalize_model_node(node)
    for model_port in (*model_node.provide_ports, *model_node.require_ports):
        _validate_scalar_port(model_port)
    return node if isinstance(node, NodeInstance) else NodeInstance(model_node)


def _integer_suffix(wire_spec: ScalarWireSpec) -> str:
    if not wire_spec.is_signed:
        return "ULL" if wire_spec.wire_size == 8 else "u"
    return "LL" if wire_spec.wire_size == 8 else ""


def _build_limit_macros(
    prefix_name: str,
    cast_type: str,
    lower_limit: int,
    upper_limit: int,
    wire_spec: ScalarWireSpec,
) -> LimitMacros:
    _validate_limit_bounds(prefix_name, lower_limit, upper_limit, wire_spec)
    assert wire_spec.type_min is not None and wire_spec.type_max is not None
    rng = RangeConstant(
        type_name=prefix_name,
        lower_limit=lower_limit,
        upper_limit=upper_limit,
        suffix=_integer_suffix(wire_spec),
    )
    return LimitMacros(
        cast_type=cast_type,
        lower_macro=f"{prefix_name}_LOWER_LIMIT",
        upper_macro=f"{prefix_name}_UPPER_LIMIT",
        range_constant=rng,
        wire_spec=wire_spec,
        check_lower=lower_limit > wire_spec.type_min,
        check_upper=upper_limit < wire_spec.type_max,
    )


def _strip_type_suffix(type_name: str) -> str:
    if len(type_name) > 2 and type_name.endswith(("_t", "_T")):
        return type_name[:-2]
    return type_name


def _format_vt_macro(type_name: str, label: str) -> tuple[str, str]:
    sanitized = _NON_IDENT_RE.sub("_", label).strip("_")
    if not sanitized:
        raise ValueError(f"Empty or invalid ValueTable label '{label}' on type '{type_name}'")
    base = _strip_type_suffix(type_name)
    if sanitized.lower().startswith(f"{base.lower()}_"):
        return "", sanitized
    prefix = f"{base.upper()}_"
    return prefix, f"{prefix}{sanitized.upper()}"


def _extract_value_table_constants(
    data_type: apx_model.DataType,
    wire_spec: ScalarWireSpec,
) -> list[ValueTableConstant]:
    if data_type.attributes is None or wire_spec.type_min is None or wire_spec.type_max is None:
        return []
    suffix = _integer_suffix(wire_spec)
    constants: list[ValueTableConstant] = []
    seen_values: dict[str, int] = {}

    for comp in data_type.attributes.computations:
        if not isinstance(comp, apx_model.ValueTable):
            continue
        if comp.lower_limit is None or not comp.values:
            continue
        # Multi-value ranges (e.g. VT(251, 254, "Error")) do not map to a single enum value.
        if comp.upper_limit is not None and (comp.upper_limit - comp.lower_limit + 1) != len(comp.values):
            continue
        for idx, label in enumerate(comp.values):
            int_val = comp.lower_limit + idx
            if int_val < wire_spec.type_min or int_val > wire_spec.type_max:
                raise ValueError(
                    f"ValueTable entry '{label}' ({int_val}) on '{data_type.name}' exceeds "
                    f"'{wire_spec.c_type}' bounds [{wire_spec.type_min}, {wire_spec.type_max}]"
                )
            prefix, macro_name = _format_vt_macro(data_type.name, label)
            prev = seen_values.get(macro_name)
            if prev is not None:
                if prev != int_val:
                    raise ValueError(
                        f"Conflicting ValueTable macro '{macro_name}' on '{data_type.name}': {prev} vs {int_val}"
                    )
                continue
            seen_values[macro_name] = int_val
            lit_name = macro_name[len(prefix):] if prefix else macro_name
            constants.append(
                ValueTableConstant(
                    cast_type=data_type.name,
                    macro_name=macro_name,
                    enum_literal=EnumLiteral(name=lit_name, value=int_val, suffix=suffix, prefix=prefix),
                    wire_spec=wire_spec,
                )
            )
    return constants


def _follow_referenced_datatype(raw_elem: apx_model.DataElement | None) -> apx_model.DataType | None:
    current = raw_elem
    while current is not None and current.type_code == apx_base.TypeCode.TYPE_REF_PTR:
        if isinstance(current.typeref, apx_model.DataType):
            return current.typeref
        break
    return None


@dataclass
class _TypeBuildAccumulator:
    impl_model: ImplementationModel
    limit_list: list[LimitMacros]
    type_limits_by_name: dict[str, LimitMacros]
    vt_list: list[ValueTableConstant]
    vt_types_seen: set[str]


def _resolve_single_port(
    port: PortInstance,
    acc: _TypeBuildAccumulator,
    *,
    create_port_types: bool = False,
) -> ResolvedScalarPort:
    wire_spec = _validate_scalar_port(port.model_port)
    raw_elem = port.model_port.data_element
    eff_elem = port.model_port.effective_element
    assert eff_elem is not None

    ref_dt = _follow_referenced_datatype(raw_elem)
    if ref_dt is not None:
        c_type_name = ref_dt.name
        if acc.impl_model.find(c_type_name) is None:
            acc.impl_model.create_scalar_type(c_type_name, wire_spec.c_type)
        dt_elem = ref_dt.data_element
        if (
            c_type_name not in acc.type_limits_by_name
            and dt_elem is not None
            and dt_elem.has_limits
            and dt_elem.lower_limit is not None
            and dt_elem.upper_limit is not None
        ):
            macros = _build_limit_macros(
                c_type_name, c_type_name, dt_elem.lower_limit, dt_elem.upper_limit, wire_spec
            )
            acc.type_limits_by_name[c_type_name] = macros
            acc.limit_list.append(macros)
        if c_type_name not in acc.vt_types_seen:
            acc.vt_types_seen.add(c_type_name)
            acc.vt_list.extend(_extract_value_table_constants(ref_dt, wire_spec))

        port_limits = acc.type_limits_by_name.get(c_type_name)
        if raw_elem is not None and raw_elem.has_limits:
            assert raw_elem.lower_limit is not None and raw_elem.upper_limit is not None
            port_prefix = f"{port.name}_Port"
            port_limits = _build_limit_macros(
                port_prefix, c_type_name, raw_elem.lower_limit, raw_elem.upper_limit, wire_spec
            )
            acc.limit_list.append(port_limits)
    elif create_port_types:
        c_type_name = f"{port.name}_t"
        if acc.impl_model.find(c_type_name) is not None:
            c_type_name = f"{port.name}_Port_t"
        acc.impl_model.create_scalar_type(c_type_name, wire_spec.c_type)
        port_limits = None
        if eff_elem.has_limits and eff_elem.lower_limit is not None and eff_elem.upper_limit is not None:
            port_limits = _build_limit_macros(
                c_type_name, c_type_name, eff_elem.lower_limit, eff_elem.upper_limit, wire_spec
            )
            acc.type_limits_by_name[c_type_name] = port_limits
            acc.limit_list.append(port_limits)
    else:
        c_type_name = wire_spec.c_type
        port_limits = None
        if eff_elem.has_limits and eff_elem.lower_limit is not None and eff_elem.upper_limit is not None:
            port_limits = _build_limit_macros(
                port.name, c_type_name, eff_elem.lower_limit, eff_elem.upper_limit, wire_spec
            )
            acc.limit_list.append(port_limits)

    return ResolvedScalarPort(
        port_instance=port,
        c_type_name=c_type_name,
        wire_spec=wire_spec,
        limits=port_limits,
    )


def _collect_header_includes(
    impl_model: ImplementationModel,
    limit_macros: Sequence[LimitMacros],
    vt_constants: Sequence[ValueTableConstant] = (),
) -> tuple[bool, bool]:
    uses_stdbool = False
    uses_stdint = False
    for dt in impl_model.get_ordered_implementation_types():
        if isinstance(dt, ar_model_elem.ScalarType):
            if dt.base_type.native_declaration == "bool":
                uses_stdbool = True
            else:
                uses_stdint = True
    for lim in limit_macros:
        if lim.wire_spec.c_type == "bool":
            uses_stdbool = True
        else:
            uses_stdint = True
    for vt in vt_constants:
        if vt.wire_spec.c_type == "bool":
            uses_stdbool = True
        else:
            uses_stdint = True
    return uses_stdbool, uses_stdint


def build_static_node_model(
    node: NodeInput,
    *,
    create_port_types: bool = False,
) -> ResolvedStaticNode:
    """Validate and resolve an APX node into a :class:`ResolvedStaticNode` for C code generation.

    Args:
        node: APX/1.3 IDL string, builder :class:`~apx.base.Node`, parsed
            :class:`~apx.model.Node`, or compiled
            :class:`~apx.runtime.node_instance.NodeInstance`.
        create_port_types: When ``True``, synthesize ``<PortName>_t`` typedefs
            for ports with inline primitive type signatures. Defaults to ``False``.

    Returns:
        A :class:`ResolvedStaticNode` populated with XML-free ``autosar.model``
        types, range limits, value-table constants, and wire-packing metadata.

    Raises:
        NotImplementedError: If ``node`` uses features that are not yet supported
            in ``py-apx``.
        ValueError: If ``node`` has invalid limits, value tables, or cannot be finalized.
    """
    node_instance = _prepare_validated_node_instance(node)

    acc = _TypeBuildAccumulator(
        impl_model=ImplementationModel.standalone(base_types="c99"),
        limit_list=[],
        type_limits_by_name={},
        vt_list=[],
        vt_types_seen=set(),
    )

    provide_resolved = tuple(
        _resolve_single_port(p, acc, create_port_types=create_port_types)
        for p in node_instance.provide_ports
    )
    require_resolved = tuple(
        _resolve_single_port(p, acc, create_port_types=create_port_types)
        for p in node_instance.require_ports
    )

    uses_stdbool, uses_stdint = _collect_header_includes(acc.impl_model, acc.limit_list, acc.vt_list)
    types_model = ResolvedTypesModel(
        title=f"static node {node_instance.name}",
        impl_model=acc.impl_model,
        limit_macros=tuple(acc.limit_list),
        value_table_constants=tuple(acc.vt_list),
        uses_stdbool=uses_stdbool,
        uses_stdint=uses_stdint,
    )

    return ResolvedStaticNode(
        node_instance=node_instance,
        types_model=types_model,
        provide_ports=provide_resolved,
        require_ports=require_resolved,
    )


def _merge_scalar_type(merged_model: ImplementationModel, dt: ar_model_elem.DataType) -> None:
    if not isinstance(dt, ar_model_elem.ScalarType):
        raise NotImplementedError(f"Type element '{type(dt).__name__}' is not yet supported in py-apx")
    native_decl = dt.base_type.native_declaration
    assert native_decl is not None
    existing = merged_model.find(dt.symbol_name)
    if existing is None:
        merged_model.create_scalar_type(dt.symbol_name, native_decl)
        return
    if not isinstance(existing, ar_model_elem.ScalarType) or existing.base_type.native_declaration != native_decl:
        existing_decl = (
            existing.base_type.native_declaration
            if isinstance(existing, ar_model_elem.ScalarType)
            else type(existing).__name__
        )
        raise ValueError(
            f"Conflicting definitions for shared type '{dt.symbol_name}': "
            f"'{existing_decl}' vs '{native_decl}'"
        )


def _merge_limit_macro(
    lim: LimitMacros,
    merged_limits: list[LimitMacros],
    seen_limits: dict[tuple[str, str], LimitMacros],
) -> None:
    key = (lim.lower_macro, lim.upper_macro)
    existing = seen_limits.get(key)
    if existing is None:
        seen_limits[key] = lim
        merged_limits.append(lim)
        return
    if (
        existing.cast_type != lim.cast_type
        or existing.range_constant.lower_limit != lim.range_constant.lower_limit
        or existing.range_constant.upper_limit != lim.range_constant.upper_limit
    ):
        raise ValueError(
            f"Conflicting definitions for shared limit macros '{lim.lower_macro}' / '{lim.upper_macro}'"
        )


def _merge_vt_constant(
    vt: ValueTableConstant,
    merged_vt: list[ValueTableConstant],
    seen_vt: dict[str, ValueTableConstant],
) -> None:
    existing = seen_vt.get(vt.macro_name)
    if existing is None:
        seen_vt[vt.macro_name] = vt
        merged_vt.append(vt)
        return
    if existing.cast_type != vt.cast_type or existing.enum_literal.value != vt.enum_literal.value:
        raise ValueError(
            f"Conflicting definitions for shared ValueTable macro '{vt.macro_name}': "
            f"({existing.cast_type}){existing.enum_literal.value} vs "
            f"({vt.cast_type}){vt.enum_literal.value}"
        )


def build_shared_types_model(
    nodes: Sequence[ResolvedStaticNode | NodeInput],
    *,
    title: str = "shared static APX nodes",
    create_port_types: bool = False,
) -> ResolvedTypesModel:
    """Merge and deduplicate C types, range limits, and value-table constants across multiple APX nodes.

    Args:
        nodes: Sequence of resolved or raw APX nodes sharing a common ``*_Types.h`` header.
        title: Human-readable target description used in the header ``\\brief`` line.
        create_port_types: Forwarded to :func:`build_static_node_model` for raw node inputs.

    Returns:
        A merged :class:`ResolvedTypesModel` preserving first-seen declaration order.

    Raises:
        ValueError: If two nodes define the same type, limit, or value-table macro incompatibly.
    """
    merged_model = ImplementationModel.standalone(base_types="c99")
    merged_limits: list[LimitMacros] = []
    seen_limits: dict[tuple[str, str], LimitMacros] = {}
    merged_vt: list[ValueTableConstant] = []
    seen_vt: dict[str, ValueTableConstant] = {}

    for item in nodes:
        resolved = (
            item
            if isinstance(item, ResolvedStaticNode)
            else build_static_node_model(item, create_port_types=create_port_types)
        )
        for dt in resolved.impl_model.get_ordered_implementation_types():
            _merge_scalar_type(merged_model, dt)
        for lim in resolved.limit_macros:
            _merge_limit_macro(lim, merged_limits, seen_limits)
        for vt in resolved.value_table_constants:
            _merge_vt_constant(vt, merged_vt, seen_vt)

    uses_stdbool, uses_stdint = _collect_header_includes(merged_model, merged_limits, merged_vt)
    return ResolvedTypesModel(
        title=title,
        impl_model=merged_model,
        limit_macros=tuple(merged_limits),
        value_table_constants=tuple(merged_vt),
        uses_stdbool=uses_stdbool,
        uses_stdint=uses_stdint,
    )
