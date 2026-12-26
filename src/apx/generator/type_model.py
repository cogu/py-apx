"""Semantic bridge from finalized APX nodes to ``autosar.model`` C types and wire metadata."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import re
from typing import Literal
from autosar.model import EnumLiteral, ImplementationModel, MemberSpec, RangeConstant
import autosar.model.element as ar_model_elem
import apx.base as apx_base
import apx.model as apx_model
from apx.parser.node import NodeParser
from apx.runtime.node_instance import NodeInstance, PortInstance

NodeInput = apx_model.Node | apx_base.Node | NodeInstance | str
_NON_IDENT_RE = re.compile(r"[^A-Za-z0-9_]")
_CAMEL_BOUNDARY_RE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|(?<=[0-9])(?=[A-Z][a-z])")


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
class LengthPrefixSpec:
    """Wire encoding metadata for a dynamic array or dynamic string length prefix.

    Attributes:
        c_type: Unsigned integer C type (``uint8_t``, ``uint16_t``, or ``uint32_t``).
        byte_size: Prefix byte width on the wire (1, 2, or 4).
        pack_fn: ``pack.h`` function used to pack the length prefix.
        unpack_fn: ``pack.h`` function used to unpack the length prefix.
    """

    c_type: str
    byte_size: int
    pack_fn: str
    unpack_fn: str


def length_prefix_spec_for(max_len: int) -> LengthPrefixSpec:
    """Return the :class:`LengthPrefixSpec` required for a dynamic array/string of capacity ``max_len``.

    Args:
        max_len: Declared maximum element or byte capacity (must be ``>= 1``).

    Returns:
        Matching 1-byte, 2-byte LE, or 4-byte LE :class:`LengthPrefixSpec`.

    Raises:
        ValueError: If ``max_len`` is outside ``[1, 4294967295]``.
    """
    if max_len < 1 or max_len > 0xFFFFFFFF:
        raise ValueError(f"Invalid dynamic array/string capacity {max_len}")
    if max_len <= 0xFF:
        return LengthPrefixSpec("uint8_t", 1, "cutil_pack_u8", "cutil_unpack_u8")
    if max_len <= 0xFFFF:
        return LengthPrefixSpec("uint16_t", 2, "cutil_pack_u16_le", "cutil_unpack_u16_le")
    return LengthPrefixSpec("uint32_t", 4, "cutil_pack_u32_le", "cutil_unpack_u32_le")


@dataclass(frozen=True)
class LengthMacro:
    """C preprocessor length or maximum-capacity constant (``*_LEN`` or ``*_MAX_LEN``).

    Attributes:
        macro_name: Uppercase C macro identifier (for example ``VIN_PREFIX_LEN``).
        value: Positive integer capacity or length.
        owner_type: Optional C typedef symbol that references this macro (placed above it).
        cast_type: Optional C type cast (for example ``uint8_t`` -> ``((uint8_t)128u)``).
    """

    macro_name: str
    value: int
    owner_type: str | None = None
    cast_type: str | None = None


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
        owner_type: Optional enclosing record typedef symbol (emits field limits right above the struct).
    """

    cast_type: str
    lower_macro: str
    upper_macro: str
    range_constant: RangeConstant
    wire_spec: ScalarWireSpec
    check_lower: bool
    check_upper: bool
    owner_type: str | None = None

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
class ScalarTypeInfo:
    """Resolved metadata for a scalar C value (integer, ``bool``, or single byte)."""

    c_type_name: str
    wire_spec: ScalarWireSpec
    limits: LimitMacros | None = None

    @property
    def wire_size(self) -> int:
        """Return wire size in bytes."""
        return self.wire_spec.wire_size


@dataclass(frozen=True)
class StringTypeInfo:
    """Resolved metadata for a fixed or dynamic ASCII/Latin-1 (``a``) or UTF-8 (``A``) string."""

    c_type_name: str | None
    max_len: int
    len_macro: str
    is_dynamic: bool
    is_utf8: bool
    length_prefix: LengthPrefixSpec | None = None

    @property
    def wire_size(self) -> int:
        """Return total static wire slot size (including length prefix if dynamic)."""
        prefix_bytes = self.length_prefix.byte_size if self.length_prefix is not None else 0
        return prefix_bytes + self.max_len


@dataclass(frozen=True)
class FixedArrayTypeInfo:
    """Resolved metadata for a fixed-length byte, scalar, or record array (``T[N]`` / ``B[N]``)."""

    elem_type: ScalarTypeInfo | RecordTypeInfo
    length: int
    len_macro: str
    is_byte_array: bool

    @property
    def wire_size(self) -> int:
        """Return total wire size in bytes."""
        return self.length * self.elem_type.wire_size


@dataclass(frozen=True)
class DynamicArrayTypeInfo:
    """Resolved metadata for a dynamic byte, scalar, or record array (``T[N*]`` / ``B[N*]``)."""

    c_type_name: str | None
    elem_type: ScalarTypeInfo | RecordTypeInfo
    max_len: int
    len_macro: str
    length_prefix: LengthPrefixSpec
    is_byte_array: bool
    pointer_style: bool = False

    @property
    def data_field_name(self) -> str:
        """Return the wrapper struct array member name (``data`` for bytes, ``elements`` otherwise)."""
        return "data" if self.is_byte_array else "elements"

    @property
    def wire_size(self) -> int:
        """Return total static wire slot size (length prefix + maximum element payload)."""
        return self.length_prefix.byte_size + (self.max_len * self.elem_type.wire_size)


@dataclass(frozen=True)
class RecordFieldInfo:
    """Resolved metadata for a single named field inside a record (``struct``)."""

    name: str
    field_type: ResolvedValueType
    wire_offset: int


@dataclass(frozen=True)
class RecordTypeInfo:
    """Resolved metadata for a C ``struct`` record (possibly containing dynamic fields or nested records)."""

    c_type_name: str
    struct_tag: str
    fields: tuple[RecordFieldInfo, ...]
    wire_size: int
    has_dynamic_field: bool


ResolvedValueType = (
    ScalarTypeInfo
    | StringTypeInfo
    | FixedArrayTypeInfo
    | DynamicArrayTypeInfo
    | RecordTypeInfo
)


@dataclass(frozen=True)
class ResolvedPort:
    """Resolved code-generation metadata for a single provide or require port.

    Attributes:
        port_instance: Compiled :class:`~apx.runtime.node_instance.PortInstance` with offset and size.
        value_type: Resolved scalar, string, array, or record type descriptor.
    """

    port_instance: PortInstance
    value_type: ResolvedValueType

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

    @property
    def data_offset(self) -> int:
        """Return the port's byte offset in the node's ``.out`` or ``.in`` buffer."""
        return self.port_instance.data_offset

    @property
    def data_size(self) -> int:
        """Return the port's wire byte length."""
        return self.port_instance.data_size

    @property
    def is_scalar(self) -> bool:
        """Return ``True`` if this port carries a scalar value."""
        return isinstance(self.value_type, ScalarTypeInfo)

    @property
    def c_type_name(self) -> str:
        """Return the C type name for scalar/struct ports (or ``char`` / element type for strings/arrays)."""
        vt = self.value_type
        if isinstance(vt, ScalarTypeInfo):
            return vt.c_type_name
        if isinstance(vt, RecordTypeInfo):
            return vt.c_type_name
        if isinstance(vt, DynamicArrayTypeInfo):
            return vt.c_type_name if vt.c_type_name is not None else "uint8_t"
        if isinstance(vt, StringTypeInfo):
            return vt.c_type_name if vt.c_type_name is not None else "char"
        return vt.elem_type.c_type_name

    @property
    def wire_spec(self) -> ScalarWireSpec:
        """Return the :class:`ScalarWireSpec` for scalar ports (raises ``TypeError`` on composite ports)."""
        if not isinstance(self.value_type, ScalarTypeInfo):
            raise TypeError(f"Port '{self.name}' is not a scalar port")
        return self.value_type.wire_spec

    @property
    def limits(self) -> LimitMacros | None:
        """Return scalar :class:`LimitMacros` if present, or ``None``."""
        if isinstance(self.value_type, ScalarTypeInfo):
            return self.value_type.limits
        return None


ResolvedScalarPort = ResolvedPort


@dataclass(frozen=True)
class ResolvedTypesModel:
    """Merged C type, length, range-limit, and value-table declarations for a ``*_Types.h`` header.

    Attributes:
        title: Descriptive header target label (for example ``"static node TempSensor"``).
        impl_model: Populated XML-free :class:`autosar.model.ImplementationModel` holding C types.
        limit_macros: Ordered tuple of deduplicated :class:`LimitMacros`.
        value_table_constants: Ordered tuple of deduplicated :class:`ValueTableConstant` entries.
        length_macros: Ordered tuple of deduplicated :class:`LengthMacro` entries.
        uses_stdbool: ``True`` if ``<stdbool.h>`` is required.
        uses_stdint: ``True`` if ``<stdint.h>`` is required.
    """

    title: str
    impl_model: ImplementationModel
    limit_macros: tuple[LimitMacros, ...]
    value_table_constants: tuple[ValueTableConstant, ...]
    length_macros: tuple[LengthMacro, ...]
    uses_stdbool: bool
    uses_stdint: bool

    @property
    def has_content(self) -> bool:
        """Return ``True`` if this types model has at least one typedef or macro to emit."""
        return bool(
            self.impl_model.get_ordered_implementation_types()
            or self.limit_macros
            or self.value_table_constants
            or self.length_macros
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
        record_types: Ordered tuple of distinct :class:`RecordTypeInfo` definitions used by this node
            (children before parents).
    """

    node_instance: NodeInstance
    types_model: ResolvedTypesModel
    provide_ports: tuple[ResolvedPort, ...]
    require_ports: tuple[ResolvedPort, ...]
    record_types: tuple[RecordTypeInfo, ...] = ()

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
    def length_macros(self) -> tuple[LengthMacro, ...]:
        """Return ordered :class:`LengthMacro` entries for this node."""
        return self.types_model.length_macros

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
        """Return ``True`` if ``<Name>_Types.h`` has types, limits, lengths, or value-table macros."""
        return self.types_model.has_content

    @property
    def node_header_uses_stdint(self) -> bool:
        """Return ``True`` if ``ApxNode_<Name>.h`` directly uses ``<stdint.h>`` types in prototypes."""
        for port in (*self.provide_ports, *self.require_ports):
            vt = port.value_type
            if isinstance(vt, ScalarTypeInfo):
                if vt.c_type_name == vt.wire_spec.c_type and vt.wire_spec.c_type != "bool":
                    return True
            elif isinstance(vt, FixedArrayTypeInfo):
                if isinstance(vt.elem_type, ScalarTypeInfo):
                    if vt.elem_type.c_type_name == vt.elem_type.wire_spec.c_type and (
                        vt.elem_type.wire_spec.c_type != "bool"
                    ):
                        return True
            elif isinstance(vt, DynamicArrayTypeInfo) and vt.pointer_style:
                return True
        return False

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


def _strip_type_suffix(type_name: str) -> str:
    if len(type_name) > 2 and type_name.endswith(("_t", "_T")):
        return type_name[:-2]
    return type_name


def _camel_to_screaming_snake(name: str) -> str:
    base = _strip_type_suffix(name)
    snake = _CAMEL_BOUNDARY_RE.sub("_", base)
    return _NON_IDENT_RE.sub("_", snake).strip("_").upper()


def _struct_tag_for(c_type_name: str) -> str:
    return f"{_strip_type_suffix(c_type_name)}_tag"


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


def _validate_element(elem: apx_model.DataElement, label: str) -> None:
    tc = elem.type_code
    if tc == apx_base.TypeCode.RECORD:
        if elem.elements is None or not elem.elements:
            raise ValueError(f"'{label}': empty record is not supported")
        for child in elem.elements:
            _validate_element(child, f"{label}.{child.name}")
        return
    if tc in (apx_base.TypeCode.CHAR, apx_base.TypeCode.CHAR8):
        if not elem.is_array or elem.array_len is None or elem.array_len < 1:
            raise NotImplementedError(
                f"'{label}': scalar character types ('a'/'A' without [N]) are not yet supported in py-apx"
            )
        return
    if tc in (apx_base.TypeCode.CHAR16, apx_base.TypeCode.CHAR32):
        raise NotImplementedError(
            f"'{label}': UTF-16/UTF-32 string types ('{tc.name}') are not yet supported in py-apx"
        )
    spec = _SCALAR_WIRE_SPECS.get(tc)
    if spec is None:
        raise NotImplementedError(
            f"'{label}': type code '{tc.name}' is not yet supported in py-apx"
        )
    if elem.has_limits and elem.lower_limit is not None and elem.upper_limit is not None:
        _validate_limit_bounds(label, elem.lower_limit, elem.upper_limit, spec)


def _validate_model_port(model_port: apx_model.Port) -> None:
    if model_port.queue_len > 0:
        raise NotImplementedError(
            f"Port '{model_port.name}': queued ports (Q[n]) are not yet supported in py-apx"
        )
    eff = model_port.effective_element
    if eff is None:
        raise ValueError(f"Port '{model_port.name}' is missing its finalized effective DataElement")
    ref_dt = _follow_referenced_datatype(model_port.data_element)
    if ref_dt is not None and ref_dt.data_element is not None and ref_dt.data_element.has_limits:
        dt_el = ref_dt.data_element
        spec = _SCALAR_WIRE_SPECS.get(eff.type_code)
        if spec is not None and dt_el.lower_limit is not None and dt_el.upper_limit is not None:
            _validate_limit_bounds(ref_dt.name, dt_el.lower_limit, dt_el.upper_limit, spec)
    _validate_element(eff, f"Port '{model_port.name}'")


def _prepare_validated_node_instance(node: NodeInput) -> NodeInstance:
    model_node = node.model_node if isinstance(node, NodeInstance) else _finalize_model_node(node)
    for model_port in (*model_node.provide_ports, *model_node.require_ports):
        _validate_model_port(model_port)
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
    *,
    owner_type: str | None = None,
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
        owner_type=owner_type,
    )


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


def _unwrap_to_concrete(elem: apx_model.DataElement) -> tuple[apx_model.DataElement, apx_model.DataType | None]:
    """Follow non-array ``TYPE_REF_PTR`` chains, returning ``(concrete_elem, innermost_datatype)``."""
    current = elem
    last_dt: apx_model.DataType | None = None
    while (
        current.type_code == apx_base.TypeCode.TYPE_REF_PTR
        and not current.is_array
        and isinstance(current.typeref, apx_model.DataType)
        and current.typeref.data_element is not None
    ):
        last_dt = current.typeref
        current = current.typeref.data_element
    return current, last_dt


@dataclass
class _TypeBuildAccumulator:
    impl_model: ImplementationModel
    limit_list: list[LimitMacros]
    type_limits_by_name: dict[str, LimitMacros]
    vt_list: list[ValueTableConstant]
    vt_types_seen: set[str]
    length_list: list[LengthMacro]
    length_seen: dict[str, LengthMacro]
    resolved_named_types: dict[str, ResolvedValueType]
    record_types: list[RecordTypeInfo]
    record_seen: set[str]
    create_port_types: bool
    dynamic_byte_array_style: Literal["struct", "pointer"]

    def add_length_macro(self, macro: LengthMacro) -> None:
        """Register a deduplicated length/capacity macro, raising on conflicting values."""
        existing = self.length_seen.get(macro.macro_name)
        if existing is not None:
            if existing.value != macro.value:
                raise ValueError(
                    f"Conflicting length macro '{macro.macro_name}': {existing.value} vs {macro.value}"
                )
            return
        self.length_seen[macro.macro_name] = macro
        self.length_list.append(macro)

    def add_record_type(self, rec: RecordTypeInfo) -> None:
        """Register a resolved record type in dependency order."""
        if rec.c_type_name not in self.record_seen:
            self.record_seen.add(rec.c_type_name)
            self.record_types.append(rec)


def _resolve_scalar(
    raw_elem: apx_model.DataElement,
    eff_elem: apx_model.DataElement,
    ref_dt: apx_model.DataType | None,
    context_name: str,
    acc: _TypeBuildAccumulator,
    *,
    is_port: bool,
    owner_record: str | None = None,
) -> ScalarTypeInfo:
    wire_spec = _SCALAR_WIRE_SPECS[eff_elem.type_code]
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
        if raw_elem.has_limits and raw_elem.lower_limit is not None and raw_elem.upper_limit is not None:
            override_prefix = (
                f"{_camel_to_screaming_snake(owner_record)}_{context_name.upper()}"
                if owner_record is not None
                else f"{context_name}_Port"
            )
            port_limits = _build_limit_macros(
                override_prefix,
                c_type_name,
                raw_elem.lower_limit,
                raw_elem.upper_limit,
                wire_spec,
                owner_type=owner_record,
            )
            acc.limit_list.append(port_limits)
        return ScalarTypeInfo(c_type_name=c_type_name, wire_spec=wire_spec, limits=port_limits)

    if is_port and acc.create_port_types:
        c_type_name = f"{context_name}_t"
        if acc.impl_model.find(c_type_name) is not None:
            c_type_name = f"{context_name}_Port_t"
        acc.impl_model.create_scalar_type(c_type_name, wire_spec.c_type)
        port_limits = None
        if eff_elem.has_limits and eff_elem.lower_limit is not None and eff_elem.upper_limit is not None:
            port_limits = _build_limit_macros(
                c_type_name, c_type_name, eff_elem.lower_limit, eff_elem.upper_limit, wire_spec
            )
            acc.type_limits_by_name[c_type_name] = port_limits
            acc.limit_list.append(port_limits)
        return ScalarTypeInfo(c_type_name=c_type_name, wire_spec=wire_spec, limits=port_limits)

    c_type_name = wire_spec.c_type
    port_limits = None
    if eff_elem.has_limits and eff_elem.lower_limit is not None and eff_elem.upper_limit is not None:
        prefix = (
            f"{_camel_to_screaming_snake(owner_record)}_{context_name.upper()}"
            if owner_record is not None
            else context_name
        )
        port_limits = _build_limit_macros(
            prefix,
            c_type_name,
            eff_elem.lower_limit,
            eff_elem.upper_limit,
            wire_spec,
            owner_type=owner_record,
        )
        acc.limit_list.append(port_limits)
    return ScalarTypeInfo(c_type_name=c_type_name, wire_spec=wire_spec, limits=port_limits)


def _resolve_string(
    concrete_elem: apx_model.DataElement,
    ref_dt: apx_model.DataType | None,
    context_name: str,
    acc: _TypeBuildAccumulator,
    *,
    is_port: bool,
    owner_record: str | None = None,
) -> StringTypeInfo:
    assert concrete_elem.array_len is not None and concrete_elem.array_len >= 1
    max_len = concrete_elem.array_len
    is_dynamic = concrete_elem.is_dynamic_array
    is_utf8 = concrete_elem.type_code == apx_base.TypeCode.CHAR8
    prefix = length_prefix_spec_for(max_len) if is_dynamic else None
    suffix_label = "MAX_LEN" if is_dynamic else "LEN"

    if ref_dt is not None:
        str_type_name = ref_dt.name
        c_type_name: str | None = str_type_name
        len_macro = f"{_camel_to_screaming_snake(ref_dt.name)}_{suffix_label}"
        acc.add_length_macro(LengthMacro(len_macro, max_len, owner_type=str_type_name))
        if acc.impl_model.find(str_type_name) is None:
            acc.impl_model.create_array_type(str_type_name, "char", max_len + 1, size_symbols=f"{len_macro} + 1u")
    elif owner_record is not None:
        c_type_name = None
        len_macro = f"{_camel_to_screaming_snake(owner_record)}_{context_name.upper()}_{suffix_label}"
        acc.add_length_macro(LengthMacro(len_macro, max_len, owner_type=owner_record))
    elif is_port and acc.create_port_types:
        str_type_name = f"{context_name}_t"
        c_type_name = str_type_name
        len_macro = f"{_camel_to_screaming_snake(context_name)}_{suffix_label}"
        acc.add_length_macro(LengthMacro(len_macro, max_len, owner_type=str_type_name))
        if acc.impl_model.find(str_type_name) is None:
            acc.impl_model.create_array_type(str_type_name, "char", max_len + 1, size_symbols=f"{len_macro} + 1u")
    else:
        c_type_name = None
        len_macro = f"{_camel_to_screaming_snake(context_name)}_{suffix_label}"
        acc.add_length_macro(LengthMacro(len_macro, max_len, owner_type=None))

    return StringTypeInfo(
        c_type_name=c_type_name,
        max_len=max_len,
        len_macro=len_macro,
        is_dynamic=is_dynamic,
        is_utf8=is_utf8,
        length_prefix=prefix,
    )


def _resolve_array_element_type(
    array_elem: apx_model.DataElement,
    eff_array_elem: apx_model.DataElement,
    base_name: str,
    acc: _TypeBuildAccumulator,
    *,
    elem_ref_dt: apx_model.DataType | None,
    owner_record: str | None,
) -> tuple[ScalarTypeInfo | RecordTypeInfo, bool]:
    if elem_ref_dt is not None and elem_ref_dt.data_element is not None:
        inner_conc, inner_dt = _unwrap_to_concrete(elem_ref_dt.data_element)
        target_dt = inner_dt if inner_dt is not None else elem_ref_dt
        if inner_conc.type_code == apx_base.TypeCode.RECORD:
            rec_info = _resolve_record(inner_conc, eff_array_elem, target_dt, base_name, acc)
            return rec_info, False
        if inner_conc.type_code in _SCALAR_WIRE_SPECS:
            scalar_info = _resolve_scalar(
                elem_ref_dt.data_element,
                eff_array_elem,
                target_dt,
                base_name,
                acc,
                is_port=False,
                owner_record=owner_record,
            )
            return scalar_info, False
        raise NotImplementedError(
            f"Nested arrays/strings inside array '{base_name}' are not yet supported in py-apx"
        )

    if eff_array_elem.type_code == apx_base.TypeCode.RECORD:
        elem_type_name = f"{_strip_type_suffix(base_name)}Elem_t"
        rec_info = _resolve_record(array_elem, eff_array_elem, None, elem_type_name, acc)
        return rec_info, False

    if eff_array_elem.type_code not in _SCALAR_WIRE_SPECS:
        raise NotImplementedError(
            f"Array element type '{eff_array_elem.type_code.name}' on '{base_name}' is not yet supported in py-apx"
        )

    wire_spec = _SCALAR_WIRE_SPECS[eff_array_elem.type_code]
    is_byte = eff_array_elem.type_code == apx_base.TypeCode.BYTE and not eff_array_elem.has_limits
    if eff_array_elem.has_limits and eff_array_elem.lower_limit is not None and eff_array_elem.upper_limit is not None:
        elem_c_type = f"{_strip_type_suffix(base_name)}Elem_t"
        if acc.impl_model.find(elem_c_type) is None:
            acc.impl_model.create_scalar_type(elem_c_type, wire_spec.c_type)
        if elem_c_type not in acc.type_limits_by_name:
            lim = _build_limit_macros(
                elem_c_type,
                elem_c_type,
                eff_array_elem.lower_limit,
                eff_array_elem.upper_limit,
                wire_spec,
            )
            acc.type_limits_by_name[elem_c_type] = lim
            acc.limit_list.append(lim)
        return ScalarTypeInfo(elem_c_type, wire_spec, acc.type_limits_by_name[elem_c_type]), False
    return ScalarTypeInfo(wire_spec.c_type, wire_spec, None), is_byte


def _resolve_array(
    raw_elem: apx_model.DataElement,
    eff_elem: apx_model.DataElement,
    ref_dt: apx_model.DataType | None,
    context_name: str,
    acc: _TypeBuildAccumulator,
    *,
    is_port: bool,
    owner_record: str | None = None,
) -> FixedArrayTypeInfo | DynamicArrayTypeInfo:
    assert eff_elem.array_len is not None and eff_elem.array_len >= 1
    arr_len = eff_elem.array_len
    is_dynamic = eff_elem.is_dynamic_array
    elem_ref_dt = (
        raw_elem.typeref
        if raw_elem.type_code == apx_base.TypeCode.TYPE_REF_PTR
        and raw_elem.is_array
        and isinstance(raw_elem.typeref, apx_model.DataType)
        else None
    )
    base_name = (
        ref_dt.name
        if ref_dt is not None
        else (f"{_strip_type_suffix(owner_record)}{context_name}" if owner_record is not None else context_name)
    )
    elem_type, is_byte_array = _resolve_array_element_type(
        raw_elem,
        eff_elem,
        base_name,
        acc,
        elem_ref_dt=elem_ref_dt,
        owner_record=owner_record,
    )

    if not is_dynamic:
        len_macro = (
            f"{_camel_to_screaming_snake(owner_record)}_{context_name.upper()}_LEN"
            if owner_record is not None and ref_dt is None
            else f"{_camel_to_screaming_snake(base_name)}_LEN"
        )
        owner = owner_record if owner_record is not None and ref_dt is None else None
        acc.add_length_macro(LengthMacro(len_macro, arr_len, owner_type=owner))
        return FixedArrayTypeInfo(
            elem_type=elem_type,
            length=arr_len,
            len_macro=len_macro,
            is_byte_array=is_byte_array,
        )

    prefix = length_prefix_spec_for(arr_len)
    len_macro = (
        f"{_camel_to_screaming_snake(owner_record)}_{context_name.upper()}_MAX_LEN"
        if owner_record is not None and ref_dt is None
        else f"{_camel_to_screaming_snake(base_name)}_MAX_LEN"
    )
    use_pointer_style = is_port and is_byte_array and acc.dynamic_byte_array_style == "pointer"
    if use_pointer_style:
        acc.add_length_macro(LengthMacro(len_macro, arr_len, owner_type=None, cast_type=prefix.c_type))
        return DynamicArrayTypeInfo(
            c_type_name=None,
            elem_type=elem_type,
            max_len=arr_len,
            len_macro=len_macro,
            length_prefix=prefix,
            is_byte_array=True,
            pointer_style=True,
        )

    c_type_name = ref_dt.name if ref_dt is not None else f"{_strip_type_suffix(base_name)}_t"
    acc.add_length_macro(LengthMacro(len_macro, arr_len, owner_type=c_type_name))
    data_field = "data" if is_byte_array else "elements"
    if acc.impl_model.find(c_type_name) is None:
        acc.impl_model.create_record_type(
            c_type_name,
            [
                MemberSpec("length", prefix.c_type),
                MemberSpec(data_field, elem_type.c_type_name, dimensions=arr_len, size_symbols=len_macro),
            ],
        )
    return DynamicArrayTypeInfo(
        c_type_name=c_type_name,
        elem_type=elem_type,
        max_len=arr_len,
        len_macro=len_macro,
        length_prefix=prefix,
        is_byte_array=is_byte_array,
        pointer_style=False,
    )


def _member_spec_for_field(field_name: str, ft: ResolvedValueType) -> MemberSpec:
    if isinstance(ft, ScalarTypeInfo):
        return MemberSpec(field_name, ft.c_type_name)
    if isinstance(ft, StringTypeInfo):
        if ft.c_type_name is not None:
            return MemberSpec(field_name, ft.c_type_name)
        return MemberSpec(field_name, "char", dimensions=ft.max_len + 1, size_symbols=f"{ft.len_macro} + 1u")
    if isinstance(ft, FixedArrayTypeInfo):
        return MemberSpec(field_name, ft.elem_type.c_type_name, dimensions=ft.length, size_symbols=ft.len_macro)
    if isinstance(ft, DynamicArrayTypeInfo):
        assert ft.c_type_name is not None
        return MemberSpec(field_name, ft.c_type_name)
    return MemberSpec(field_name, ft.c_type_name)


def _resolve_record(
    raw_rec_elem: apx_model.DataElement,
    eff_rec_elem: apx_model.DataElement,
    ref_dt: apx_model.DataType | None,
    context_name: str,
    acc: _TypeBuildAccumulator,
) -> RecordTypeInfo:
    if ref_dt is not None:
        c_type_name = ref_dt.name
    elif context_name.endswith(("_t", "_T")):
        c_type_name = context_name
    else:
        c_type_name = f"{context_name}_t"

    cached = acc.resolved_named_types.get(c_type_name)
    if isinstance(cached, RecordTypeInfo):
        return cached

    assert raw_rec_elem.elements is not None and eff_rec_elem.elements is not None
    assert len(raw_rec_elem.elements) == len(eff_rec_elem.elements)

    fields: list[RecordFieldInfo] = []
    member_specs: list[MemberSpec] = []
    wire_offset = 0
    has_dynamic = False

    for raw_child, eff_child in zip(raw_rec_elem.elements, eff_rec_elem.elements):
        field_name = raw_child.name
        assert field_name is not None
        field_type = _resolve_element(
            raw_child,
            eff_child,
            field_name,
            acc,
            is_port=False,
            owner_record=c_type_name,
        )
        if isinstance(field_type, StringTypeInfo) and field_type.is_dynamic:
            has_dynamic = True
        elif isinstance(field_type, DynamicArrayTypeInfo):
            has_dynamic = True
        elif isinstance(field_type, RecordTypeInfo) and field_type.has_dynamic_field:
            has_dynamic = True
        fields.append(RecordFieldInfo(name=field_name, field_type=field_type, wire_offset=wire_offset))
        member_specs.append(_member_spec_for_field(field_name, field_type))
        wire_offset += field_type.wire_size

    if acc.impl_model.find(c_type_name) is None:
        acc.impl_model.create_record_type(c_type_name, member_specs)

    rec_info = RecordTypeInfo(
        c_type_name=c_type_name,
        struct_tag=_struct_tag_for(c_type_name),
        fields=tuple(fields),
        wire_size=wire_offset,
        has_dynamic_field=has_dynamic,
    )
    acc.resolved_named_types[c_type_name] = rec_info
    acc.add_record_type(rec_info)
    return rec_info


def _resolve_element(
    raw_elem: apx_model.DataElement,
    eff_elem: apx_model.DataElement,
    context_name: str,
    acc: _TypeBuildAccumulator,
    *,
    is_port: bool,
    owner_record: str | None = None,
) -> ResolvedValueType:
    # Handle array-of-named-type (e.g. T["Coord2D_t"][4]) before unwrapping TYPE_REF_PTR.
    if raw_elem.type_code == apx_base.TypeCode.TYPE_REF_PTR and raw_elem.is_array:
        return _resolve_array(
            raw_elem, eff_elem, None, context_name, acc, is_port=is_port, owner_record=owner_record
        )

    concrete_elem, ref_dt = _unwrap_to_concrete(raw_elem)
    if ref_dt is not None and not raw_elem.has_limits and ref_dt.name in acc.resolved_named_types:
        cached = acc.resolved_named_types[ref_dt.name]
        # Dynamic byte arrays may differ in pointer vs struct style if reused across port/field
        if not (
            isinstance(cached, DynamicArrayTypeInfo)
            and cached.is_byte_array
            and not is_port
            and cached.pointer_style
        ):
            return cached

    if eff_elem.type_code in (apx_base.TypeCode.CHAR, apx_base.TypeCode.CHAR8):
        res: ResolvedValueType = _resolve_string(
            concrete_elem, ref_dt, context_name, acc, is_port=is_port, owner_record=owner_record
        )
    elif eff_elem.is_array:
        res = _resolve_array(
            concrete_elem, eff_elem, ref_dt, context_name, acc, is_port=is_port, owner_record=owner_record
        )
    elif eff_elem.type_code == apx_base.TypeCode.RECORD:
        res = _resolve_record(concrete_elem, eff_elem, ref_dt, context_name, acc)
    else:
        res = _resolve_scalar(
            raw_elem, eff_elem, ref_dt, context_name, acc, is_port=is_port, owner_record=owner_record
        )

    if ref_dt is not None and not raw_elem.has_limits:
        acc.resolved_named_types.setdefault(ref_dt.name, res)
    return res


def _resolve_single_port(
    port: PortInstance,
    acc: _TypeBuildAccumulator,
) -> ResolvedPort:
    raw_elem = port.model_port.data_element
    eff_elem = port.model_port.effective_element
    assert raw_elem is not None and eff_elem is not None
    value_type = _resolve_element(raw_elem, eff_elem, port.name, acc, is_port=True)
    return ResolvedPort(port_instance=port, value_type=value_type)


def _scan_impl_type_includes(dt: ar_model_elem.DataType) -> tuple[bool, bool]:
    uses_stdbool = False
    uses_stdint = False
    if isinstance(dt, ar_model_elem.ScalarType):
        native = dt.base_type.native_declaration
        if native == "bool":
            uses_stdbool = True
        elif native != "char":
            uses_stdint = True
    elif isinstance(dt, ar_model_elem.ArrayType):
        leaf = dt.leaf_element.data_type if dt.leaf_element is not None else None
        if isinstance(leaf, ar_model_elem.ScalarType):
            b, s = _scan_impl_type_includes(leaf)
            uses_stdbool |= b
            uses_stdint |= s
    elif isinstance(dt, ar_model_elem.RecordType):
        for el in dt.sub_elements:
            if el.data_type is not None:
                b, s = _scan_impl_type_includes(el.data_type)
                uses_stdbool |= b
                uses_stdint |= s
    return uses_stdbool, uses_stdint


def _collect_header_includes(
    impl_model: ImplementationModel,
    limit_macros: Sequence[LimitMacros],
    vt_constants: Sequence[ValueTableConstant] = (),
    length_macros: Sequence[LengthMacro] = (),
) -> tuple[bool, bool]:
    uses_stdbool = False
    uses_stdint = False
    for dt in impl_model.get_ordered_implementation_types():
        b, s = _scan_impl_type_includes(dt)
        uses_stdbool |= b
        uses_stdint |= s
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
    for lm in length_macros:
        if lm.cast_type is not None and lm.cast_type != "bool":
            uses_stdint = True
    return uses_stdbool, uses_stdint


def build_static_node_model(
    node: NodeInput,
    *,
    create_port_types: bool = False,
    dynamic_byte_array_style: Literal["struct", "pointer"] = "struct",
) -> ResolvedStaticNode:
    """Validate and resolve an APX node into a :class:`ResolvedStaticNode` for C code generation.

    Args:
        node: APX/1.3 IDL string, builder :class:`~apx.base.Node`, parsed
            :class:`~apx.model.Node`, or compiled
            :class:`~apx.runtime.node_instance.NodeInstance`.
        create_port_types: When ``True``, synthesize ``<PortName>_t`` typedefs
            for ports with inline primitive type signatures. Defaults to ``False``.
        dynamic_byte_array_style: ``"struct"`` (wrapper struct) or ``"pointer"``
            (pointer+length / zero-copy) for top-level ``B[N*]`` ports.

    Returns:
        A :class:`ResolvedStaticNode` populated with XML-free ``autosar.model``
        types, length constants, range limits, value-table constants, and wire metadata.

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
        length_list=[],
        length_seen={},
        resolved_named_types={},
        record_types=[],
        record_seen=set(),
        create_port_types=create_port_types,
        dynamic_byte_array_style=dynamic_byte_array_style,
    )

    provide_resolved = tuple(_resolve_single_port(p, acc) for p in node_instance.provide_ports)
    require_resolved = tuple(_resolve_single_port(p, acc) for p in node_instance.require_ports)

    uses_stdbool, uses_stdint = _collect_header_includes(
        acc.impl_model, acc.limit_list, acc.vt_list, acc.length_list
    )
    types_model = ResolvedTypesModel(
        title=f"static node {node_instance.name}",
        impl_model=acc.impl_model,
        limit_macros=tuple(acc.limit_list),
        value_table_constants=tuple(acc.vt_list),
        length_macros=tuple(acc.length_list),
        uses_stdbool=uses_stdbool,
        uses_stdint=uses_stdint,
    )

    return ResolvedStaticNode(
        node_instance=node_instance,
        types_model=types_model,
        provide_ports=provide_resolved,
        require_ports=require_resolved,
        record_types=tuple(acc.record_types),
    )


def _describe_impl_type(dt: ar_model_elem.DataType) -> tuple[object, ...]:
    if isinstance(dt, ar_model_elem.ScalarType):
        return ("scalar", dt.base_type.native_declaration)
    if isinstance(dt, ar_model_elem.RefType):
        return ("ref", dt.impl_type.symbol_name if dt.impl_type is not None else dt.symbol_name)
    if isinstance(dt, ar_model_elem.ArrayType):
        leaf = dt.leaf_element.data_type if dt.leaf_element is not None else None
        leaf_desc = _describe_impl_type(leaf) if leaf is not None else ("none",)
        return ("array", tuple(dt.c_dimensions), leaf_desc)
    if isinstance(dt, ar_model_elem.RecordType):
        members = tuple(
            (el.name, _describe_impl_type(el.data_type) if el.data_type is not None else ("none",))
            for el in dt.sub_elements
        )
        return ("record", members)
    return (type(dt).__name__,)


def _type_name_from_element(dt: ar_model_elem.DataType) -> str:
    if isinstance(dt, ar_model_elem.ScalarType):
        assert dt.base_type.native_declaration is not None
        return dt.base_type.native_declaration
    if isinstance(dt, ar_model_elem.RefType):
        return dt.impl_type.symbol_name if dt.impl_type is not None else dt.symbol_name
    if isinstance(dt, ar_model_elem.ImplementationType):
        return dt.symbol_name
    raise TypeError(f"Unsupported autosar.model DataType: {type(dt).__name__}")


def _merge_impl_type(merged_model: ImplementationModel, dt: ar_model_elem.ImplementationType) -> None:
    existing = merged_model.find(dt.symbol_name)
    if existing is not None:
        if _describe_impl_type(existing) != _describe_impl_type(dt):
            raise ValueError(
                f"Conflicting definitions for shared type '{dt.symbol_name}': "
                f"{_describe_impl_type(existing)} vs {_describe_impl_type(dt)}"
            )
        return

    if isinstance(dt, ar_model_elem.ScalarType):
        native_decl = dt.base_type.native_declaration
        assert native_decl is not None
        merged_model.create_scalar_type(dt.symbol_name, native_decl)
        return

    if isinstance(dt, ar_model_elem.ArrayType):
        leaf = dt.leaf_element.data_type if dt.leaf_element is not None else None
        assert leaf is not None
        elem_type_name = _type_name_from_element(leaf)
        c_dims = dt.c_dimensions
        dims = list(dt.dimensions)
        size_syms: list[str | None] | None = (
            [str(d) if isinstance(d, str) else None for d in c_dims] if c_dims else None
        )
        merged_model.create_array_type(dt.symbol_name, elem_type_name, dims, size_symbols=size_syms)
        return

    if isinstance(dt, ar_model_elem.RecordType):
        specs: list[MemberSpec] = []
        for el in dt.sub_elements:
            assert el.name is not None
            sub_dt = el.data_type
            assert sub_dt is not None
            if isinstance(sub_dt, ar_model_elem.ArrayType):
                leaf = sub_dt.leaf_element.data_type if sub_dt.leaf_element is not None else None
                assert leaf is not None
                elem_name = _type_name_from_element(leaf)
                c_dims = sub_dt.c_dimensions
                size_syms_m: list[str | None] | None = (
                    [str(d) if isinstance(d, str) else None for d in c_dims] if c_dims else None
                )
                specs.append(
                    MemberSpec(el.name, elem_name, dimensions=list(sub_dt.dimensions), size_symbols=size_syms_m)
                )
            else:
                specs.append(MemberSpec(el.name, _type_name_from_element(sub_dt)))
        merged_model.create_record_type(dt.symbol_name, specs)
        return

    raise NotImplementedError(f"Type element '{type(dt).__name__}' is not yet supported in py-apx")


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


def _merge_length_macro(
    lm: LengthMacro,
    merged_lengths: list[LengthMacro],
    seen_lengths: dict[str, LengthMacro],
) -> None:
    existing = seen_lengths.get(lm.macro_name)
    if existing is None:
        seen_lengths[lm.macro_name] = lm
        merged_lengths.append(lm)
        return
    if existing.value != lm.value or existing.cast_type != lm.cast_type:
        raise ValueError(
            f"Conflicting definitions for shared length macro '{lm.macro_name}': "
            f"{existing.value} vs {lm.value}"
        )


def build_shared_types_model(
    nodes: Sequence[ResolvedStaticNode | NodeInput],
    *,
    title: str = "shared static APX nodes",
    create_port_types: bool = False,
    dynamic_byte_array_style: Literal["struct", "pointer"] = "struct",
) -> ResolvedTypesModel:
    """Merge and deduplicate C types, length constants, range limits, and value tables across nodes.

    Args:
        nodes: Sequence of resolved or raw APX nodes sharing a common ``*_Types.h`` header.
        title: Human-readable target description used in the header ``\\brief`` line.
        create_port_types: Forwarded to :func:`build_static_node_model` for raw node inputs.
        dynamic_byte_array_style: Forwarded to :func:`build_static_node_model` for raw node inputs.

    Returns:
        A merged :class:`ResolvedTypesModel` preserving dependency order.

    Raises:
        ValueError: If two nodes define the same type, length, limit, or value-table macro incompatibly.
    """
    merged_model = ImplementationModel.standalone(base_types="c99")
    merged_limits: list[LimitMacros] = []
    seen_limits: dict[tuple[str, str], LimitMacros] = {}
    merged_vt: list[ValueTableConstant] = []
    seen_vt: dict[str, ValueTableConstant] = {}
    merged_lengths: list[LengthMacro] = []
    seen_lengths: dict[str, LengthMacro] = {}

    for item in nodes:
        resolved = (
            item
            if isinstance(item, ResolvedStaticNode)
            else build_static_node_model(
                item,
                create_port_types=create_port_types,
                dynamic_byte_array_style=dynamic_byte_array_style,
            )
        )
        for dt in resolved.impl_model.get_ordered_implementation_types():
            _merge_impl_type(merged_model, dt)
        for lim in resolved.limit_macros:
            _merge_limit_macro(lim, merged_limits, seen_limits)
        for vt in resolved.value_table_constants:
            _merge_vt_constant(vt, merged_vt, seen_vt)
        for lm in resolved.length_macros:
            _merge_length_macro(lm, merged_lengths, seen_lengths)

    uses_stdbool, uses_stdint = _collect_header_includes(
        merged_model, merged_limits, merged_vt, merged_lengths
    )
    return ResolvedTypesModel(
        title=title,
        impl_model=merged_model,
        limit_macros=tuple(merged_limits),
        value_table_constants=tuple(merged_vt),
        length_macros=tuple(merged_lengths),
        uses_stdbool=uses_stdbool,
        uses_stdint=uses_stdint,
    )
