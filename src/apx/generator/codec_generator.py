"""C AST emitters for packing, unpacking, Write, Read, and callback dispatch of APX values."""
from __future__ import annotations

from dataclasses import dataclass
import cfile
import cfile.core
from apx.generator.type_model import (
    DynamicArrayTypeInfo,
    FixedArrayTypeInfo,
    LengthPrefixSpec,
    LimitMacros,
    RecordTypeInfo,
    ResolvedPort,
    ResolvedStaticNode,
    ResolvedValueType,
    ScalarTypeInfo,
    StringTypeInfo,
)

_C = cfile.CFactory()


def port_id_macro(node_name: str, port: ResolvedPort) -> str:
    """Return the uppercase C port-ID macro name for ``port``."""
    direction = "PROVIDE" if port.is_provide else "REQUIRE"
    return f"APX_{node_name.upper()}_{direction}_PORT_{port.name.upper()}"


def offset_macro(port: ResolvedPort) -> str:
    """Return the ``APX_TX_OFFSET_*`` / ``APX_RX_OFFSET_*`` macro name for ``port``."""
    prefix = "TX" if port.is_provide else "RX"
    return f"APX_{prefix}_OFFSET_{port.name.upper()}"


def length_macro(port: ResolvedPort) -> str:
    """Return the ``APX_TX_LEN_*`` / ``APX_RX_LEN_*`` macro name for ``port``."""
    prefix = "TX" if port.is_provide else "RX"
    return f"APX_{prefix}_LEN_{port.name.upper()}"


def wire_size_macro(c_type_name: str) -> str:
    """Return the ``APX_WIRE_SIZE_<TYPE>`` macro name for a record type."""
    return f"APX_WIRE_SIZE_{c_type_name.upper()}"


def _collect_record_types_from_value(
    vt: ResolvedValueType,
    out: list[RecordTypeInfo],
    seen: set[str],
) -> None:
    if isinstance(vt, RecordTypeInfo):
        if vt.c_type_name in seen:
            return
        for field in vt.fields:
            _collect_record_types_from_value(field.field_type, out, seen)
        seen.add(vt.c_type_name)
        out.append(vt)
    elif isinstance(vt, (FixedArrayTypeInfo, DynamicArrayTypeInfo)) and isinstance(vt.elem_type, RecordTypeInfo):
        _collect_record_types_from_value(vt.elem_type, out, seen)


def collect_record_helpers(
    resolved: ResolvedStaticNode,
) -> tuple[list[RecordTypeInfo], list[RecordTypeInfo]]:
    """Collect deduplicated record types needing ``pack_*`` and ``unpack_*`` helpers (children before parents)."""
    pack_recs: list[RecordTypeInfo] = []
    pack_seen: set[str] = set()
    for port in resolved.provide_ports:
        _collect_record_types_from_value(port.value_type, pack_recs, pack_seen)

    unpack_recs: list[RecordTypeInfo] = []
    unpack_seen: set[str] = set()
    for port in resolved.require_ports:
        _collect_record_types_from_value(port.value_type, unpack_recs, unpack_seen)

    return pack_recs, unpack_recs


def make_pack_record_function(rec: RecordTypeInfo) -> cfile.core.Function:
    """Create the ``cfile`` Function signature for ``static apx_error_t pack_<RecordType>(...)``."""
    return _C.function(
        f"pack_{rec.c_type_name}",
        "apx_error_t",
        static=True,
        params=[
            _C.variable("buf", "uint8_t", pointer=True),
            _C.variable("size", "apx_size_t"),
            _C.variable("val", _C.type(rec.c_type_name, const=True), pointer=True),
        ],
    )


def make_unpack_record_function(rec: RecordTypeInfo) -> cfile.core.Function:
    """Create the ``cfile`` Function signature for ``static apx_error_t unpack_<RecordType>(...)``."""
    return _C.function(
        f"unpack_{rec.c_type_name}",
        "apx_error_t",
        static=True,
        params=[
            _C.variable("buf", _C.type("uint8_t", const=True), pointer=True),
            _C.variable("size", "apx_size_t"),
            _C.variable("val", rec.c_type_name, pointer=True),
        ],
    )


def build_range_condition(var_name: str, limits: LimitMacros) -> str:
    """Build a warning-free C boolean expression testing if ``var_name`` is out of bounds."""
    checks: list[str] = []
    if limits.check_lower:
        checks.append(f"({var_name} < {limits.lower_macro})")
    if limits.check_upper:
        checks.append(f"({var_name} > {limits.upper_macro})")
    if len(checks) == 1:
        return checks[0].strip("()")
    return " || ".join(checks)


def zero_init_literal(vt: ScalarTypeInfo) -> str:
    """Return the warning-free C zero literal for a scalar type."""
    if vt.wire_spec.c_type == "bool":
        return "false"
    if not vt.wire_spec.is_signed:
        return "0ULL" if vt.wire_spec.wire_size == 8 else "0u"
    return "0LL" if vt.wire_spec.wire_size == 8 else "0"


def pack_scalar_stmt(buf_expr: str, val_expr: str, vt: ScalarTypeInfo) -> cfile.core.Statement:
    """Emit a C statement packing a scalar expression into ``buf_expr``."""
    if vt.wire_spec.c_type == "bool":
        return _C.statement(_C.assignment(f"{buf_expr}[0]", f"{val_expr} ? 1u : 0u"))
    if vt.wire_spec.pack_fn is None:
        return _C.statement(_C.assignment(f"{buf_expr}[0]", val_expr))
    return _C.statement(_C.fn_call(vt.wire_spec.pack_fn, [f"&{buf_expr}[0]", val_expr]))


def pack_scalar_at_offset_stmt(
    buf_var: str,
    offset_expr: str,
    val_expr: str,
    vt: ScalarTypeInfo,
) -> cfile.core.Statement:
    """Emit a C statement packing a scalar expression into ``buf_var[offset_expr]``."""
    if vt.wire_spec.c_type == "bool":
        return _C.statement(_C.assignment(f"{buf_var}[{offset_expr}]", f"{val_expr} ? 1u : 0u"))
    if vt.wire_spec.pack_fn is None:
        return _C.statement(_C.assignment(f"{buf_var}[{offset_expr}]", val_expr))
    return _C.statement(_C.fn_call(vt.wire_spec.pack_fn, [f"&{buf_var}[{offset_expr}]", val_expr]))


def unpack_scalar_at_offset_expr(
    buf_var: str,
    offset_expr: str,
    vt: ScalarTypeInfo,
) -> str:
    """Return a C expression unpacking a scalar from ``buf_var[offset_expr]``."""
    if vt.wire_spec.c_type == "bool":
        return f"({buf_var}[{offset_expr}] != 0u)"
    if vt.wire_spec.unpack_fn is None:
        return f"{buf_var}[{offset_expr}]"
    return f"{vt.wire_spec.unpack_fn}(&{buf_var}[{offset_expr}])"


def pack_length_prefix_stmt(
    buf_var: str,
    offset_expr: str,
    len_expr: str,
    prefix: LengthPrefixSpec,
) -> cfile.core.Statement:
    """Emit a C statement writing a 1/2/4-byte dynamic length prefix."""
    if prefix.byte_size == 1:
        return _C.statement(_C.fn_call(prefix.pack_fn, [f"&{buf_var}[{offset_expr}]", f"(uint8_t){len_expr}"]))
    if prefix.byte_size == 2:
        return _C.statement(_C.fn_call(prefix.pack_fn, [f"&{buf_var}[{offset_expr}]", f"(uint16_t){len_expr}"]))
    return _C.statement(_C.fn_call(prefix.pack_fn, [f"&{buf_var}[{offset_expr}]", f"(uint32_t){len_expr}"]))


def unpack_length_prefix_expr(
    buf_var: str,
    offset_expr: str,
    prefix: LengthPrefixSpec,
) -> str:
    """Return a C expression reading a 1/2/4-byte dynamic length prefix."""
    return f"{prefix.unpack_fn}(&{buf_var}[{offset_expr}])"


@dataclass(frozen=True)
class SourceIncludes:
    """Derived C include flags for ``ApxNode_<Name>.c``."""

    needs_bstr: bool
    needs_utf8: bool
    needs_string_h: bool
    needs_stdlib_h: bool


def _scan_value_type_includes(vt: ResolvedValueType) -> tuple[bool, bool]:
    if isinstance(vt, StringTypeInfo):
        return True, vt.is_utf8
    if isinstance(vt, RecordTypeInfo):
        needs_bstr = False
        needs_utf8 = False
        for field in vt.fields:
            b, u = _scan_value_type_includes(field.field_type)
            needs_bstr |= b
            needs_utf8 |= u
        return needs_bstr, needs_utf8
    if isinstance(vt, (FixedArrayTypeInfo, DynamicArrayTypeInfo)) and isinstance(vt.elem_type, RecordTypeInfo):
        return _scan_value_type_includes(vt.elem_type)
    return False, False


def analyze_source_includes(
    resolved: ResolvedStaticNode,
    *,
    has_any_callback: bool,
    stack_buffer_limit: int,
) -> SourceIncludes:
    """Determine optional C headers required by ``ApxNode_<Name>.c``."""
    needs_bstr = False
    needs_utf8 = False
    needs_string_h = has_any_callback
    needs_stdlib_h = False

    for port in (*resolved.provide_ports, *resolved.require_ports):
        b, u = _scan_value_type_includes(port.value_type)
        needs_bstr |= b
        needs_utf8 |= u
        if not port.is_scalar:
            needs_string_h = True
        if 0 < stack_buffer_limit < port.data_size:
            needs_stdlib_h = True

    return SourceIncludes(
        needs_bstr=needs_bstr,
        needs_utf8=needs_utf8,
        needs_string_h=needs_string_h,
        needs_stdlib_h=needs_stdlib_h,
    )


def make_write_function(node_name: str, port: ResolvedPort) -> cfile.core.Function:
    """Create the ``cfile`` Function signature for ``ApxNode_Write_<Node>_<Port>``."""
    vt = port.value_type
    if isinstance(vt, ScalarTypeInfo):
        params = [_C.variable("val", vt.c_type_name)]
    elif isinstance(vt, StringTypeInfo):
        params = [_C.variable("val", _C.type("char", const=True), pointer=True)]
    elif isinstance(vt, FixedArrayTypeInfo):
        params = [_C.variable("val", _C.type(vt.elem_type.c_type_name, const=True), pointer=True)]
    elif isinstance(vt, DynamicArrayTypeInfo):
        if vt.pointer_style:
            params = [
                _C.variable("data", _C.type("uint8_t", const=True), pointer=True),
                _C.variable("length", vt.length_prefix.c_type),
            ]
        else:
            assert vt.c_type_name is not None
            params = [_C.variable("val", _C.type(vt.c_type_name, const=True), pointer=True)]
    else:
        params = [_C.variable("val", _C.type(vt.c_type_name, const=True), pointer=True)]
    return _C.function(f"ApxNode_Write_{node_name}_{port.name}", "apx_error_t", params=params)


def make_read_function(node_name: str, port: ResolvedPort) -> cfile.core.Function:
    """Create the ``cfile`` Function signature for ``ApxNode_Read_<Node>_<Port>``."""
    vt = port.value_type
    if isinstance(vt, ScalarTypeInfo):
        params = [_C.variable("val", vt.c_type_name, pointer=True)]
    elif isinstance(vt, StringTypeInfo):
        params = [_C.variable("val", "char", pointer=True)]
    elif isinstance(vt, FixedArrayTypeInfo):
        params = [_C.variable("val", vt.elem_type.c_type_name, pointer=True)]
    elif isinstance(vt, DynamicArrayTypeInfo):
        if vt.pointer_style:
            params = [
                _C.variable("dest", "uint8_t", pointer=True),
                _C.variable("dest_capacity", vt.length_prefix.c_type),
                _C.variable("length", vt.length_prefix.c_type, pointer=True),
            ]
        else:
            assert vt.c_type_name is not None
            params = [_C.variable("val", vt.c_type_name, pointer=True)]
    else:
        params = [_C.variable("val", vt.c_type_name, pointer=True)]
    return _C.function(f"ApxNode_Read_{node_name}_{port.name}", "apx_error_t", params=params)


def port_needs_unpack_helper(port: ResolvedPort) -> bool:
    """Return ``True`` if a require port uses a ``static apx_error_t unpack_<Port>(...)`` helper."""
    vt = port.value_type
    return not (isinstance(vt, DynamicArrayTypeInfo) and vt.pointer_style)


def make_unpack_helper_function(port: ResolvedPort) -> cfile.core.Function:
    """Create the ``cfile`` Function signature for ``static apx_error_t unpack_<Port>(...)``."""
    vt = port.value_type
    if isinstance(vt, ScalarTypeInfo):
        val_param = _C.variable("val", vt.c_type_name, pointer=True)
    elif isinstance(vt, StringTypeInfo):
        val_param = _C.variable("val", "char", pointer=True)
    elif isinstance(vt, FixedArrayTypeInfo):
        val_param = _C.variable("val", vt.elem_type.c_type_name, pointer=True)
    elif isinstance(vt, DynamicArrayTypeInfo):
        assert vt.c_type_name is not None
        val_param = _C.variable("val", vt.c_type_name, pointer=True)
    else:
        val_param = _C.variable("val", vt.c_type_name, pointer=True)
    return _C.function(
        f"unpack_{port.name}",
        "apx_error_t",
        static=True,
        params=[
            _C.variable("buf", _C.type("uint8_t", const=True), pointer=True),
            _C.variable("size", "apx_size_t"),
            val_param,
        ],
    )


def _use_heap_scratch(port: ResolvedPort, stack_buffer_limit: int) -> bool:
    return 0 < stack_buffer_limit < port.data_size


def _emit_buffer_alloc_and_write(
    body: cfile.core.Sequence,
    port: ResolvedPort,
    pack_stmts: list[cfile.core.Element],
    *,
    zero_fill: bool,
    stack_buffer_limit: int,
    pack_can_fail: bool = False,
) -> None:
    len_macro = length_macro(port)
    off_macro = offset_macro(port)
    if _use_heap_scratch(port, stack_buffer_limit):
        buf_var = _C.variable("buf", "uint8_t", pointer=True)
        alloc_fn = f"(uint8_t *)calloc(1u, {len_macro})" if zero_fill else f"(uint8_t *)malloc({len_macro})"
        body.append(_C.declaration_statement(buf_var, alloc_fn))
        body.append(_C.if_statement("buf == NULL", _C.sequence([_C.return_statement("APX_MEM_ERROR")])))
        if pack_can_fail:
            body.append(_C.declaration_statement(_C.variable("rc", "apx_error_t"), "APX_NO_ERROR"))
            body.extend(_C.sequence(pack_stmts))
            body.append(
                _C.if_statement(
                    "rc == APX_NO_ERROR",
                    _C.sequence([
                        _C.statement(
                            _C.assignment(
                                "rc",
                                _C.fn_call(
                                    "apx_static_node_write_provide_data", ["m_node", off_macro, "buf", len_macro]
                                ),
                            )
                        )
                    ]),
                )
            )
            body.append(_C.statement(_C.fn_call("free", ["buf"])))
            body.append(_C.return_statement("rc"))
        else:
            body.extend(_C.sequence(pack_stmts))
            rc_var = _C.variable("rc", "apx_error_t", const=True)
            body.append(
                _C.declaration_statement(
                    rc_var,
                    _C.fn_call("apx_static_node_write_provide_data", ["m_node", off_macro, "buf", len_macro]),
                )
            )
            body.append(_C.statement(_C.fn_call("free", ["buf"])))
            body.append(_C.return_statement("rc"))
    else:
        buf_var = _C.variable("buf", "uint8_t", array=len_macro)
        body.append(_C.declaration_statement(buf_var))
        if zero_fill:
            body.append(_C.statement(_C.fn_call("memset", ["&buf[0]", "0", "sizeof(buf)"])))
        if pack_can_fail:
            body.append(_C.declaration_statement(_C.variable("rc", "apx_error_t"), "APX_NO_ERROR"))
            body.extend(_C.sequence(pack_stmts))
            body.append(_C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])))
        else:
            body.extend(_C.sequence(pack_stmts))
        body.append(
            _C.return_statement(
                _C.fn_call("apx_static_node_write_provide_data", ["m_node", off_macro, "&buf[0]", "sizeof(buf)"])
            )
        )


def build_write_definition(
    node_name: str,
    port: ResolvedPort,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    """Build the C function definition for ``ApxNode_Write_<Node>_<Port>``."""
    fn = make_write_function(node_name, port)
    vt = port.value_type

    if isinstance(vt, ScalarTypeInfo):
        return _build_write_scalar(fn, port, vt)
    if isinstance(vt, StringTypeInfo):
        return _build_write_string(fn, port, vt, stack_buffer_limit=stack_buffer_limit)
    if isinstance(vt, FixedArrayTypeInfo):
        return _build_write_fixed_array(fn, port, vt, stack_buffer_limit=stack_buffer_limit)
    if isinstance(vt, DynamicArrayTypeInfo):
        if vt.pointer_style:
            return _build_write_dynamic_bytes_pointer(fn, port, vt, stack_buffer_limit=stack_buffer_limit)
        return _build_write_dynamic_array_struct(fn, port, vt, stack_buffer_limit=stack_buffer_limit)
    return _build_write_record(fn, port, vt, stack_buffer_limit=stack_buffer_limit)


def _build_write_record(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: RecordTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    body = _C.sequence([
        _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
    ])
    size_expr = length_macro(port) if _use_heap_scratch(port, stack_buffer_limit) else "sizeof(buf)"
    buf_ptr = "buf" if _use_heap_scratch(port, stack_buffer_limit) else "&buf[0]"
    pack_stmts: list[cfile.core.Element] = [
        _C.statement(_C.assignment("rc", _C.fn_call(f"pack_{vt.c_type_name}", [buf_ptr, size_expr, "val"])))
    ]
    _emit_buffer_alloc_and_write(
        body,
        port,
        pack_stmts,
        zero_fill=False,
        stack_buffer_limit=stack_buffer_limit,
        pack_can_fail=True,
    )
    return _C.declaration(fn, body)


def _build_write_scalar(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: ScalarTypeInfo,
) -> cfile.core.Declaration:
    len_macro = length_macro(port)
    off_macro = offset_macro(port)
    body = _C.sequence([
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
    ])
    if vt.limits is not None and vt.limits.needs_runtime_check:
        body.append(
            _C.if_statement(
                build_range_condition("val", vt.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    buf_var = _C.variable("buf", "uint8_t", array=len_macro)
    body.append(_C.declaration_statement(buf_var))
    body.append(pack_scalar_stmt("buf", "val", vt))
    body.append(
        _C.return_statement(
            _C.fn_call("apx_static_node_write_provide_data", ["m_node", off_macro, "&buf[0]", "sizeof(buf)"])
        )
    )
    return _C.declaration(fn, body)


def _build_write_string(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: StringTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    body = _C.sequence([
        _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
        _C.declaration_statement(
            _C.variable("len", "size_t", const=True),
            _C.fn_call("bstr_strlen", ["val", f"{vt.len_macro} + 1u"]),
        ),
        _C.if_statement(f"len > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")])),
    ])
    if vt.is_utf8:
        body.append(
            _C.if_statement(
                "!adt_utf8_is_valid((uint8_t const *)val, len)",
                _C.sequence([_C.return_statement("APX_VALUE_CONVERSION_ERROR")]),
            )
        )

    pack_stmts: list[cfile.core.Element] = []
    if vt.is_dynamic and vt.length_prefix is not None:
        pack_stmts.append(pack_length_prefix_stmt("buf", "0", "len", vt.length_prefix))
        payload_off = f"{vt.length_prefix.byte_size}"
    else:
        payload_off = "0"
    pack_stmts.append(
        _C.if_statement(
            "len > 0u",
            _C.sequence([_C.statement(_C.fn_call("memcpy", [f"&buf[{payload_off}]", "val", "len"]))]),
        )
    )
    _emit_buffer_alloc_and_write(body, port, pack_stmts, zero_fill=True, stack_buffer_limit=stack_buffer_limit)
    return _C.declaration(fn, body)


def _build_write_fixed_array(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: FixedArrayTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    body = _C.sequence([
        _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
    ])
    if vt.is_byte_array:
        body.append(
            _C.return_statement(
                _C.fn_call(
                    "apx_static_node_write_provide_data",
                    ["m_node", offset_macro(port), "val", f"(apx_size_t){vt.len_macro}"],
                )
            )
        )
        return _C.declaration(fn, body)

    if isinstance(vt.elem_type, RecordTypeInfo):
        rec = vt.elem_type
        ws = wire_size_macro(rec.c_type_name)
        loop_body = _C.sequence([
            _C.statement(
                _C.assignment(
                    "rc",
                    _C.fn_call(f"pack_{rec.c_type_name}", [f"&buf[i * {ws}]", ws, "&val[i]"]),
                )
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.break_statement()])),
        ])
        pack_stmts: list[cfile.core.Element] = [_C.for_loop("size_t i = 0u", f"i < {vt.len_macro}", "++i", loop_body)]
        _emit_buffer_alloc_and_write(
            body,
            port,
            pack_stmts,
            zero_fill=False,
            stack_buffer_limit=stack_buffer_limit,
            pack_can_fail=True,
        )
        return _C.declaration(fn, body)

    elem = vt.elem_type
    if elem.limits is not None and elem.limits.needs_runtime_check:
        body.append(
            _C.for_loop(
                "size_t i = 0u",
                f"i < {vt.len_macro}",
                "++i",
                _C.sequence([
                    _C.if_statement(
                        build_range_condition("val[i]", elem.limits),
                        _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                    )
                ]),
            )
        )
    stride = elem.wire_spec.wire_size
    off_expr = "i" if stride == 1 else f"i * {stride}u"
    pack_stmts = [
        _C.for_loop(
            "size_t i = 0u",
            f"i < {vt.len_macro}",
            "++i",
            _C.sequence([pack_scalar_at_offset_stmt("buf", off_expr, "val[i]", elem)]),
        )
    ]
    _emit_buffer_alloc_and_write(body, port, pack_stmts, zero_fill=False, stack_buffer_limit=stack_buffer_limit)
    return _C.declaration(fn, body)


def _build_write_dynamic_bytes_pointer(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: DynamicArrayTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    body = _C.sequence([
        _C.if_statement(
            "(length > 0u) && (data == NULL)",
            _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
        ),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
        _C.if_statement(f"length > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")])),
    ])
    pack_stmts: list[cfile.core.Element] = [
        pack_length_prefix_stmt("buf", "0", "length", vt.length_prefix),
        _C.if_statement(
            "length > 0u",
            _C.sequence([
                _C.statement(_C.fn_call("memcpy", [f"&buf[{vt.length_prefix.byte_size}u]", "data", "length"]))
            ]),
        ),
    ]
    _emit_buffer_alloc_and_write(body, port, pack_stmts, zero_fill=True, stack_buffer_limit=stack_buffer_limit)
    return _C.declaration(fn, body)


def _build_write_dynamic_array_struct(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: DynamicArrayTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    body = _C.sequence([
        _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
        _C.if_statement(f"val->length > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")])),
    ])
    prefix_bytes = vt.length_prefix.byte_size
    field_name = vt.data_field_name

    if vt.is_byte_array:
        pack_stmts: list[cfile.core.Element] = [
            pack_length_prefix_stmt("buf", "0", "val->length", vt.length_prefix),
            _C.if_statement(
                "val->length > 0u",
                _C.sequence([
                    _C.statement(
                        _C.fn_call("memcpy", [f"&buf[{prefix_bytes}]", f"&val->{field_name}[0]", "val->length"])
                    )
                ]),
            ),
        ]
        _emit_buffer_alloc_and_write(body, port, pack_stmts, zero_fill=True, stack_buffer_limit=stack_buffer_limit)
        return _C.declaration(fn, body)

    if isinstance(vt.elem_type, RecordTypeInfo):
        rec = vt.elem_type
        ws = wire_size_macro(rec.c_type_name)
        idx_type = vt.length_prefix.c_type
        loop_body = _C.sequence([
            _C.statement(
                _C.assignment(
                    "rc",
                    _C.fn_call(
                        f"pack_{rec.c_type_name}",
                        [f"&buf[{prefix_bytes}u + ((size_t)i * {ws})]", ws, f"&val->{field_name}[i]"],
                    ),
                )
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.break_statement()])),
        ])
        pack_stmts = [
            pack_length_prefix_stmt("buf", "0", "val->length", vt.length_prefix),
            _C.for_loop(f"{idx_type} i = 0u", "i < val->length", "++i", loop_body),
        ]
        _emit_buffer_alloc_and_write(
            body,
            port,
            pack_stmts,
            zero_fill=True,
            stack_buffer_limit=stack_buffer_limit,
            pack_can_fail=True,
        )
        return _C.declaration(fn, body)

    elem = vt.elem_type
    idx_type = vt.length_prefix.c_type
    if elem.limits is not None and elem.limits.needs_runtime_check:
        body.append(
            _C.for_loop(
                f"{idx_type} i = 0u",
                "i < val->length",
                "++i",
                _C.sequence([
                    _C.if_statement(
                        build_range_condition(f"val->{field_name}[i]", elem.limits),
                        _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                    )
                ]),
            )
        )
    stride = elem.wire_spec.wire_size
    off_expr = f"{prefix_bytes}u + (size_t)i" if stride == 1 else f"{prefix_bytes}u + ((size_t)i * {stride}u)"
    pack_stmts = [
        pack_length_prefix_stmt("buf", "0", "val->length", vt.length_prefix),
        _C.for_loop(
            f"{idx_type} i = 0u",
            "i < val->length",
            "++i",
            _C.sequence([pack_scalar_at_offset_stmt("buf", off_expr, f"val->{field_name}[i]", elem)]),
        ),
    ]
    _emit_buffer_alloc_and_write(body, port, pack_stmts, zero_fill=True, stack_buffer_limit=stack_buffer_limit)
    return _C.declaration(fn, body)


def build_read_definition(
    node_name: str,
    port: ResolvedPort,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    """Build the C function definition for ``ApxNode_Read_<Node>_<Port>``."""
    fn = make_read_function(node_name, port)
    vt = port.value_type
    if isinstance(vt, DynamicArrayTypeInfo) and vt.pointer_style:
        return _build_read_dynamic_bytes_pointer(fn, port, vt, stack_buffer_limit=stack_buffer_limit)

    len_macro = length_macro(port)
    off_macro = offset_macro(port)
    body = _C.sequence([
        _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
    ])
    if _use_heap_scratch(port, stack_buffer_limit):
        buf_var = _C.variable("buf", "uint8_t", pointer=True)
        body.append(_C.declaration_statement(buf_var, f"(uint8_t *)malloc({len_macro})"))
        body.append(_C.if_statement("buf == NULL", _C.sequence([_C.return_statement("APX_MEM_ERROR")])))
        body.append(
            _C.declaration_statement(
                _C.variable("rc", "apx_error_t"),
                _C.fn_call("apx_static_node_read_require_data", ["m_node", off_macro, "buf", len_macro]),
            )
        )
        body.append(
            _C.if_statement(
                "rc == APX_NO_ERROR",
                _C.sequence([
                    _C.statement(_C.assignment("rc", _C.fn_call(f"unpack_{port.name}", ["buf", len_macro, "val"])))
                ]),
            )
        )
        body.append(_C.statement(_C.fn_call("free", ["buf"])))
        body.append(_C.return_statement("rc"))
    else:
        buf_var = _C.variable("buf", "uint8_t", array=len_macro)
        rc_var = _C.variable("rc", "apx_error_t", const=True)
        body.extend(_C.sequence([
            _C.declaration_statement(buf_var),
            _C.declaration_statement(
                rc_var,
                _C.fn_call("apx_static_node_read_require_data", ["m_node", off_macro, "&buf[0]", "sizeof(buf)"]),
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])),
            _C.return_statement(_C.fn_call(f"unpack_{port.name}", ["&buf[0]", "sizeof(buf)", "val"])),
        ]))
    return _C.declaration(fn, body)


def _build_read_dynamic_bytes_pointer(
    fn: cfile.core.Function,
    port: ResolvedPort,
    vt: DynamicArrayTypeInfo,
    *,
    stack_buffer_limit: int,
) -> cfile.core.Declaration:
    len_macro = length_macro(port)
    off_macro = offset_macro(port)
    prefix = vt.length_prefix
    body = _C.sequence([
        _C.if_statement(
            "(length == NULL) || ((dest_capacity > 0u) && (dest == NULL))",
            _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
        ),
        _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
    ])

    if _use_heap_scratch(port, stack_buffer_limit):
        buf_var = _C.variable("buf", "uint8_t", pointer=True)
        body.append(_C.declaration_statement(buf_var, f"(uint8_t *)malloc({len_macro})"))
        body.append(_C.if_statement("buf == NULL", _C.sequence([_C.return_statement("APX_MEM_ERROR")])))
        body.append(
            _C.declaration_statement(
                _C.variable("rc", "apx_error_t"),
                _C.fn_call("apx_static_node_read_require_data", ["m_node", off_macro, "buf", len_macro]),
            )
        )
        check_len = _C.if_statement(
            f"wire_len > {vt.len_macro}",
            _C.sequence([_C.statement(_C.assignment("rc", "APX_VALUE_LENGTH_ERROR"))]),
        )
        check_len.else_if(
            "wire_len > dest_capacity",
            _C.sequence([_C.statement(_C.assignment("rc", "APX_BUFFER_BOUNDARY_ERROR"))]),
        )
        check_len.else_branch(
            _C.sequence([
                _C.if_statement(
                    "wire_len > 0u",
                    _C.sequence([
                        _C.statement(_C.fn_call("memcpy", ["dest", f"&buf[{prefix.byte_size}u]", "wire_len"]))
                    ]),
                ),
                _C.statement(_C.assignment("*length", "wire_len")),
            ])
        )
        body.append(
            _C.if_statement(
                "rc == APX_NO_ERROR",
                _C.sequence([
                    _C.declaration_statement(
                        _C.variable("wire_len", prefix.c_type, const=True),
                        unpack_length_prefix_expr("buf", "0", prefix),
                    ),
                    check_len,
                ]),
            )
        )
        body.append(_C.statement(_C.fn_call("free", ["buf"])))
        body.append(_C.return_statement("rc"))
    else:
        buf_var = _C.variable("buf", "uint8_t", array=len_macro)
        body.extend(_C.sequence([
            _C.declaration_statement(buf_var),
            _C.declaration_statement(
                _C.variable("rc", "apx_error_t", const=True),
                _C.fn_call("apx_static_node_read_require_data", ["m_node", off_macro, "&buf[0]", "sizeof(buf)"]),
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])),
            _C.declaration_statement(
                _C.variable("wire_len", prefix.c_type, const=True),
                unpack_length_prefix_expr("buf", "0", prefix),
            ),
            _C.if_statement(f"wire_len > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")])),
            _C.if_statement(
                "wire_len > dest_capacity", _C.sequence([_C.return_statement("APX_BUFFER_BOUNDARY_ERROR")])
            ),
            _C.if_statement(
                "wire_len > 0u",
                _C.sequence([
                    _C.statement(_C.fn_call("memcpy", ["dest", f"&buf[{prefix.byte_size}u]", "wire_len"]))
                ]),
            ),
            _C.statement(_C.assignment("*length", "wire_len")),
            _C.return_statement("APX_NO_ERROR"),
        ]))
    return _C.declaration(fn, body)


def build_unpack_helper_definition(port: ResolvedPort) -> cfile.core.Declaration:
    """Build the C function definition for ``static apx_error_t unpack_<Port>(...)``."""
    fn = make_unpack_helper_function(port)
    vt = port.value_type
    len_macro = length_macro(port)
    body = _C.sequence([
        _C.if_statement(
            f"(buf == NULL) || (val == NULL) || (size < {len_macro})",
            _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
        ),
    ])

    if isinstance(vt, ScalarTypeInfo):
        unpack_expr = unpack_scalar_at_offset_expr("buf", "0", vt)
        if vt.limits is not None and vt.limits.needs_runtime_check:
            parsed_var = _C.variable("parsed", vt.c_type_name, const=True)
            body.append(_C.declaration_statement(parsed_var, unpack_expr))
            body.append(
                _C.if_statement(
                    build_range_condition("parsed", vt.limits),
                    _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                )
            )
            body.append(_C.statement(_C.assignment("*val", "parsed")))
        else:
            body.append(_C.statement(_C.assignment("*val", unpack_expr)))
        body.append(_C.return_statement("APX_NO_ERROR"))
        return _C.declaration(fn, body)

    if isinstance(vt, StringTypeInfo):
        return _build_unpack_string(fn, body, vt)
    if isinstance(vt, FixedArrayTypeInfo):
        return _build_unpack_fixed_array(fn, body, vt)
    if isinstance(vt, DynamicArrayTypeInfo):
        return _build_unpack_dynamic_array_struct(fn, body, vt)
    return _C.declaration(
        fn,
        _C.sequence([_C.return_statement(_C.fn_call(f"unpack_{vt.c_type_name}", ["buf", "size", "val"]))]),
    )


def _build_unpack_string(
    fn: cfile.core.Function,
    body: cfile.core.Sequence,
    vt: StringTypeInfo,
) -> cfile.core.Declaration:
    if vt.is_dynamic and vt.length_prefix is not None:
        prefix = vt.length_prefix
        body.append(
            _C.declaration_statement(
                _C.variable("len", prefix.c_type, const=True),
                unpack_length_prefix_expr("buf", "0", prefix),
            )
        )
        body.append(
            _C.if_statement(f"len > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")]))
        )
        payload_off = f"{prefix.byte_size}"
    else:
        body.append(
            _C.declaration_statement(
                _C.variable("len", "size_t", const=True),
                _C.fn_call("bstr_strlen", ["(char const *)&buf[0]", vt.len_macro]),
            )
        )
        payload_off = "0"

    if vt.is_utf8:
        body.append(
            _C.if_statement(
                f"!adt_utf8_is_valid(&buf[{payload_off}], len)",
                _C.sequence([_C.return_statement("APX_VALUE_CONVERSION_ERROR")]),
            )
        )
    body.append(
        _C.if_statement(
            "len > 0u",
            _C.sequence([_C.statement(_C.fn_call("memcpy", ["val", f"&buf[{payload_off}]", "len"]))]),
        )
    )
    body.append(_C.statement(_C.assignment("val[len]", "'\\0'")))
    body.append(_C.return_statement("APX_NO_ERROR"))
    return _C.declaration(fn, body)


def _build_unpack_fixed_array(
    fn: cfile.core.Function,
    body: cfile.core.Sequence,
    vt: FixedArrayTypeInfo,
) -> cfile.core.Declaration:
    if vt.is_byte_array:
        body.append(_C.statement(_C.fn_call("memcpy", ["val", "&buf[0]", vt.len_macro])))
        body.append(_C.return_statement("APX_NO_ERROR"))
        return _C.declaration(fn, body)

    if isinstance(vt.elem_type, RecordTypeInfo):
        rec = vt.elem_type
        ws = wire_size_macro(rec.c_type_name)
        body.append(_C.declaration_statement(_C.variable("tmp", rec.c_type_name, array=vt.len_macro)))
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable("rc", "apx_error_t", const=True),
                _C.fn_call(f"unpack_{rec.c_type_name}", [f"&buf[i * {ws}]", ws, "&tmp[i]"]),
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])),
        ])
        body.append(_C.for_loop("size_t i = 0u", f"i < {vt.len_macro}", "++i", loop_body))
        body.append(_C.statement(_C.fn_call("memcpy", ["val", "&tmp[0]", "sizeof(tmp)"])))
        body.append(_C.return_statement("APX_NO_ERROR"))
        return _C.declaration(fn, body)

    elem = vt.elem_type
    body.append(_C.declaration_statement(_C.variable("tmp", elem.c_type_name, array=vt.len_macro)))
    stride = elem.wire_spec.wire_size
    off_expr = "i" if stride == 1 else f"i * {stride}u"
    loop_body = _C.sequence([
        _C.statement(_C.assignment("tmp[i]", unpack_scalar_at_offset_expr("buf", off_expr, elem))),
    ])
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition("tmp[i]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    body.append(_C.for_loop("size_t i = 0u", f"i < {vt.len_macro}", "++i", loop_body))
    body.append(_C.statement(_C.fn_call("memcpy", ["val", "&tmp[0]", "sizeof(tmp)"])))
    body.append(_C.return_statement("APX_NO_ERROR"))
    return _C.declaration(fn, body)


def _build_unpack_dynamic_array_struct(
    fn: cfile.core.Function,
    body: cfile.core.Sequence,
    vt: DynamicArrayTypeInfo,
) -> cfile.core.Declaration:
    prefix = vt.length_prefix
    assert vt.c_type_name is not None
    field_name = vt.data_field_name
    body.append(
        _C.declaration_statement(
            _C.variable("len", prefix.c_type, const=True),
            unpack_length_prefix_expr("buf", "0", prefix),
        )
    )
    body.append(_C.if_statement(f"len > {vt.len_macro}", _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")])))

    if vt.is_byte_array:
        body.extend(_C.sequence([
            _C.statement(_C.fn_call("memset", ["val", "0", "sizeof(*val)"])),
            _C.statement(_C.assignment("val->length", "len")),
            _C.if_statement(
                "len > 0u",
                _C.sequence([
                    _C.statement(_C.fn_call("memcpy", [f"&val->{field_name}[0]", f"&buf[{prefix.byte_size}]", "len"]))
                ]),
            ),
            _C.return_statement("APX_NO_ERROR"),
        ]))
        return _C.declaration(fn, body)

    if isinstance(vt.elem_type, RecordTypeInfo):
        rec = vt.elem_type
        ws = wire_size_macro(rec.c_type_name)
        body.extend(_C.sequence([
            _C.declaration_statement(_C.variable("tmp", vt.c_type_name)),
            _C.statement(_C.fn_call("memset", ["&tmp", "0", "sizeof(tmp)"])),
            _C.statement(_C.assignment("tmp.length", "len")),
        ]))
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable("rc", "apx_error_t", const=True),
                _C.fn_call(
                    f"unpack_{rec.c_type_name}",
                    [f"&buf[{prefix.byte_size}u + ((size_t)i * {ws})]", ws, f"&tmp.{field_name}[i]"],
                ),
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])),
        ])
        body.append(_C.for_loop(f"{prefix.c_type} i = 0u", "i < len", "++i", loop_body))
        body.append(_C.statement(_C.assignment("*val", "tmp")))
        body.append(_C.return_statement("APX_NO_ERROR"))
        return _C.declaration(fn, body)

    elem = vt.elem_type
    stride = elem.wire_spec.wire_size
    off_expr = (
        f"{prefix.byte_size}u + (size_t)i"
        if stride == 1
        else f"{prefix.byte_size}u + ((size_t)i * {stride}u)"
    )
    body.extend(_C.sequence([
        _C.declaration_statement(_C.variable("tmp", vt.c_type_name)),
        _C.statement(_C.fn_call("memset", ["&tmp", "0", "sizeof(tmp)"])),
        _C.statement(_C.assignment("tmp.length", "len")),
    ]))
    loop_body = _C.sequence([
        _C.statement(_C.assignment(f"tmp.{field_name}[i]", unpack_scalar_at_offset_expr("buf", off_expr, elem))),
    ])
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition(f"tmp.{field_name}[i]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    body.append(_C.for_loop(f"{prefix.c_type} i = 0u", "i < len", "++i", loop_body))
    body.append(_C.statement(_C.assignment("*val", "tmp")))
    body.append(_C.return_statement("APX_NO_ERROR"))
    return _C.declaration(fn, body)


def build_dispatch_wrapper_definition(
    fn: cfile.core.Function,
    node_name: str,
    port: ResolvedPort,
    cbk_name: str,
    on_read_error_cbk: str | None,
) -> cfile.core.Declaration:
    """Build ``static void on_require_port_<Port>_written(void *arg, uint8_t const *data, apx_size_t size)``."""
    vt = port.value_type
    id_macro = port_id_macro(node_name, port)

    if isinstance(vt, DynamicArrayTypeInfo) and vt.pointer_style:
        prefix = vt.length_prefix
        err_arg_stmts: list[cfile.core.Element] = []
        if on_read_error_cbk is not None:
            err_arg_stmts.append(_C.statement(_C.fn_call(on_read_error_cbk, [id_macro, "APX_INVALID_ARGUMENT_ERROR"])))
        err_arg_stmts.append(_C.return_statement())

        err_len_stmts: list[cfile.core.Element] = []
        if on_read_error_cbk is not None:
            err_len_stmts.append(_C.statement(_C.fn_call(on_read_error_cbk, [id_macro, "APX_VALUE_LENGTH_ERROR"])))
        err_len_stmts.append(_C.return_statement())

        body = _C.sequence([
            _C.statement("(void)arg"),
            _C.if_statement(f"(data == NULL) || (size < {length_macro(port)})", _C.sequence(err_arg_stmts)),
            _C.declaration_statement(
                _C.variable("len", prefix.c_type, const=True),
                unpack_length_prefix_expr("data", "0", prefix),
            ),
            _C.if_statement(f"len > {vt.len_macro}", _C.sequence(err_len_stmts)),
            _C.statement(_C.fn_call(cbk_name, [f"&data[{prefix.byte_size}u]", "len"])),
        ])
        return _C.declaration(fn, body)

    if isinstance(vt, ScalarTypeInfo):
        val_decl: cfile.core.Element = _C.declaration_statement(
            _C.variable("val", vt.c_type_name), zero_init_literal(vt)
        )
        unpack_arg = "&val"
        cbk_arg = "val"
    elif isinstance(vt, StringTypeInfo):
        if vt.c_type_name is not None:
            val_decl = _C.declaration_statement(_C.variable("val", vt.c_type_name))
        else:
            val_decl = _C.declaration_statement(_C.variable("val", "char", array=f"{vt.len_macro} + 1u"))
        unpack_arg = "&val[0]"
        cbk_arg = "&val[0]"
    elif isinstance(vt, FixedArrayTypeInfo):
        val_decl = _C.declaration_statement(_C.variable("val", vt.elem_type.c_type_name, array=vt.len_macro))
        unpack_arg = "&val[0]"
        cbk_arg = "&val[0]"
    elif isinstance(vt, DynamicArrayTypeInfo):
        assert vt.c_type_name is not None
        val_decl = _C.declaration_statement(_C.variable("val", vt.c_type_name))
        unpack_arg = "&val"
        cbk_arg = "&val"
    else:
        val_decl = _C.declaration_statement(_C.variable("val", vt.c_type_name))
        unpack_arg = "&val"
        cbk_arg = "&val"

    rc_var = _C.variable("rc", "apx_error_t", const=True)
    if_stmt = _C.if_statement(
        "rc == APX_NO_ERROR",
        _C.sequence([_C.statement(_C.fn_call(cbk_name, [cbk_arg]))]),
    )
    if on_read_error_cbk is not None:
        if_stmt.else_branch(
            _C.sequence([_C.statement(_C.fn_call(on_read_error_cbk, [id_macro, "rc"]))])
        )
    body = _C.sequence([
        _C.statement("(void)arg"),
        val_decl,
        _C.declaration_statement(rc_var, _C.fn_call(f"unpack_{port.name}", ["data", "size", unpack_arg])),
        if_stmt,
    ])
    return _C.declaration(fn, body)


def _record_needs_zero_fill(rec: RecordTypeInfo) -> bool:
    if rec.has_dynamic_field:
        return True
    return any(isinstance(field.field_type, StringTypeInfo) for field in rec.fields)


def build_pack_record_definition(rec: RecordTypeInfo) -> cfile.core.Declaration:
    """Build ``static apx_error_t pack_<RecordType>(uint8_t *buf, apx_size_t size, <Type> const *val)``."""
    fn = make_pack_record_function(rec)
    ws = wire_size_macro(rec.c_type_name)
    body = _C.sequence([
        _C.if_statement(
            f"(buf == NULL) || (val == NULL) || (size < {ws})",
            _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
        ),
    ])
    if _record_needs_zero_fill(rec):
        body.append(_C.statement(_C.fn_call("memset", ["buf", "0", ws])))

    for idx, field in enumerate(rec.fields):
        ft = field.field_type
        off = field.wire_offset
        val_expr = f"val->{field.name}"
        if isinstance(ft, ScalarTypeInfo):
            if ft.limits is not None and ft.limits.needs_runtime_check:
                body.append(
                    _C.if_statement(
                        build_range_condition(val_expr, ft.limits),
                        _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                    )
                )
            body.append(pack_scalar_at_offset_stmt("buf", f"{off}u", val_expr, ft))
        elif isinstance(ft, StringTypeInfo):
            len_var = f"len_{idx}"
            body.extend(_C.sequence([
                _C.declaration_statement(
                    _C.variable(len_var, "size_t", const=True),
                    _C.fn_call("bstr_strlen", [f"&{val_expr}[0]", f"{ft.len_macro} + 1u"]),
                ),
                _C.if_statement(
                    f"{len_var} > {ft.len_macro}",
                    _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")]),
                ),
            ]))
            if ft.is_utf8:
                body.append(
                    _C.if_statement(
                        f"!adt_utf8_is_valid((uint8_t const *)&{val_expr}[0], {len_var})",
                        _C.sequence([_C.return_statement("APX_VALUE_CONVERSION_ERROR")]),
                    )
                )
            payload_off = off
            if ft.is_dynamic and ft.length_prefix is not None:
                body.append(pack_length_prefix_stmt("buf", f"{off}u", len_var, ft.length_prefix))
                payload_off = off + ft.length_prefix.byte_size
            body.append(
                _C.if_statement(
                    f"{len_var} > 0u",
                    _C.sequence([
                        _C.statement(_C.fn_call("memcpy", [f"&buf[{payload_off}u]", f"&{val_expr}[0]", len_var]))
                    ]),
                )
            )
        elif isinstance(ft, FixedArrayTypeInfo):
            _append_pack_record_fixed_array(body, val_expr, off, ft, idx)
        elif isinstance(ft, DynamicArrayTypeInfo):
            _append_pack_record_dynamic_array(body, val_expr, off, ft, idx)
        else:
            child_ws = wire_size_macro(ft.c_type_name)
            rc_name = f"rc_{idx}"
            body.extend(_C.sequence([
                _C.declaration_statement(
                    _C.variable(rc_name, "apx_error_t", const=True),
                    _C.fn_call(f"pack_{ft.c_type_name}", [f"&buf[{off}u]", child_ws, f"&{val_expr}"]),
                ),
                _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
            ]))

    body.append(_C.return_statement("APX_NO_ERROR"))
    return _C.declaration(fn, body)


def _append_pack_record_fixed_array(
    body: cfile.core.Sequence,
    val_expr: str,
    off: int,
    ft: FixedArrayTypeInfo,
    idx: int,
) -> None:
    if ft.is_byte_array:
        body.append(_C.statement(_C.fn_call("memcpy", [f"&buf[{off}u]", f"&{val_expr}[0]", ft.len_macro])))
        return
    iv = f"i_{idx}"
    if isinstance(ft.elem_type, RecordTypeInfo):
        child = ft.elem_type
        cws = wire_size_macro(child.c_type_name)
        rc_name = f"rc_{idx}"
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable(rc_name, "apx_error_t", const=True),
                _C.fn_call(f"pack_{child.c_type_name}", [f"&buf[{off}u + ({iv} * {cws})]", cws, f"&{val_expr}[{iv}]"]),
            ),
            _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
        ])
        body.append(_C.for_loop(f"size_t {iv} = 0u", f"{iv} < {ft.len_macro}", f"++{iv}", loop_body))
        return
    elem = ft.elem_type
    stride = elem.wire_spec.wire_size
    off_expr = f"{off}u + {iv}" if stride == 1 else f"{off}u + ({iv} * {stride}u)"
    loop_body = _C.sequence()
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition(f"{val_expr}[{iv}]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    loop_body.append(pack_scalar_at_offset_stmt("buf", off_expr, f"{val_expr}[{iv}]", elem))
    body.append(_C.for_loop(f"size_t {iv} = 0u", f"{iv} < {ft.len_macro}", f"++{iv}", loop_body))


def _append_pack_record_dynamic_array(
    body: cfile.core.Sequence,
    val_expr: str,
    off: int,
    ft: DynamicArrayTypeInfo,
    idx: int,
) -> None:
    prefix = ft.length_prefix
    payload_off = off + prefix.byte_size
    df = ft.data_field_name
    body.append(
        _C.if_statement(
            f"{val_expr}.length > {ft.len_macro}",
            _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")]),
        )
    )
    body.append(pack_length_prefix_stmt("buf", f"{off}u", f"{val_expr}.length", prefix))
    if ft.is_byte_array:
        body.append(
            _C.if_statement(
                f"{val_expr}.length > 0u",
                _C.sequence([
                    _C.statement(
                        _C.fn_call("memcpy", [f"&buf[{payload_off}u]", f"&{val_expr}.{df}[0]", f"{val_expr}.length"])
                    )
                ]),
            )
        )
        return
    iv = f"i_{idx}"
    if isinstance(ft.elem_type, RecordTypeInfo):
        child = ft.elem_type
        cws = wire_size_macro(child.c_type_name)
        rc_name = f"rc_{idx}"
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable(rc_name, "apx_error_t", const=True),
                _C.fn_call(
                    f"pack_{child.c_type_name}",
                    [f"&buf[{payload_off}u + ((size_t){iv} * {cws})]", cws, f"&{val_expr}.{df}[{iv}]"],
                ),
            ),
            _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
        ])
        body.append(_C.for_loop(f"{prefix.c_type} {iv} = 0u", f"{iv} < {val_expr}.length", f"++{iv}", loop_body))
        return
    elem = ft.elem_type
    stride = elem.wire_spec.wire_size
    off_expr = (
        f"{payload_off}u + (size_t){iv}"
        if stride == 1
        else f"{payload_off}u + ((size_t){iv} * {stride}u)"
    )
    loop_body = _C.sequence()
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition(f"{val_expr}.{df}[{iv}]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    loop_body.append(pack_scalar_at_offset_stmt("buf", off_expr, f"{val_expr}.{df}[{iv}]", elem))
    body.append(_C.for_loop(f"{prefix.c_type} {iv} = 0u", f"{iv} < {val_expr}.length", f"++{iv}", loop_body))


def build_unpack_record_definition(rec: RecordTypeInfo) -> cfile.core.Declaration:
    """Build ``static apx_error_t unpack_<RecordType>(uint8_t const *buf, apx_size_t size, <Type> *val)``."""
    fn = make_unpack_record_function(rec)
    ws = wire_size_macro(rec.c_type_name)
    body = _C.sequence([
        _C.if_statement(
            f"(buf == NULL) || (val == NULL) || (size < {ws})",
            _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
        ),
        _C.declaration_statement(_C.variable("tmp", rec.c_type_name)),
        _C.statement(_C.fn_call("memset", ["&tmp", "0", "sizeof(tmp)"])),
    ])

    for idx, field in enumerate(rec.fields):
        ft = field.field_type
        off = field.wire_offset
        dst_expr = f"tmp.{field.name}"
        if isinstance(ft, ScalarTypeInfo):
            body.append(_C.statement(_C.assignment(dst_expr, unpack_scalar_at_offset_expr("buf", f"{off}u", ft))))
            if ft.limits is not None and ft.limits.needs_runtime_check:
                body.append(
                    _C.if_statement(
                        build_range_condition(dst_expr, ft.limits),
                        _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                    )
                )
        elif isinstance(ft, StringTypeInfo):
            len_var = f"len_{idx}"
            if ft.is_dynamic and ft.length_prefix is not None:
                prefix = ft.length_prefix
                body.append(
                    _C.declaration_statement(
                        _C.variable(len_var, prefix.c_type, const=True),
                        unpack_length_prefix_expr("buf", f"{off}u", prefix),
                    )
                )
                body.append(
                    _C.if_statement(
                        f"{len_var} > {ft.len_macro}",
                        _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")]),
                    )
                )
                payload_off = off + prefix.byte_size
            else:
                body.append(
                    _C.declaration_statement(
                        _C.variable(len_var, "size_t", const=True),
                        _C.fn_call("bstr_strlen", [f"(char const *)&buf[{off}u]", ft.len_macro]),
                    )
                )
                payload_off = off
            if ft.is_utf8:
                body.append(
                    _C.if_statement(
                        f"!adt_utf8_is_valid(&buf[{payload_off}u], {len_var})",
                        _C.sequence([_C.return_statement("APX_VALUE_CONVERSION_ERROR")]),
                    )
                )
            body.append(
                _C.if_statement(
                    f"{len_var} > 0u",
                    _C.sequence([
                        _C.statement(_C.fn_call("memcpy", [f"&{dst_expr}[0]", f"&buf[{payload_off}u]", len_var]))
                    ]),
                )
            )
            body.append(_C.statement(_C.assignment(f"{dst_expr}[{len_var}]", "'\\0'")))
        elif isinstance(ft, FixedArrayTypeInfo):
            _append_unpack_record_fixed_array(body, dst_expr, off, ft, idx)
        elif isinstance(ft, DynamicArrayTypeInfo):
            _append_unpack_record_dynamic_array(body, dst_expr, off, ft, idx)
        else:
            child_ws = wire_size_macro(ft.c_type_name)
            rc_name = f"rc_{idx}"
            body.extend(_C.sequence([
                _C.declaration_statement(
                    _C.variable(rc_name, "apx_error_t", const=True),
                    _C.fn_call(f"unpack_{ft.c_type_name}", [f"&buf[{off}u]", child_ws, f"&{dst_expr}"]),
                ),
                _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
            ]))

    body.append(_C.statement(_C.assignment("*val", "tmp")))
    body.append(_C.return_statement("APX_NO_ERROR"))
    return _C.declaration(fn, body)


def _append_unpack_record_fixed_array(
    body: cfile.core.Sequence,
    dst_expr: str,
    off: int,
    ft: FixedArrayTypeInfo,
    idx: int,
) -> None:
    if ft.is_byte_array:
        body.append(_C.statement(_C.fn_call("memcpy", [f"&{dst_expr}[0]", f"&buf[{off}u]", ft.len_macro])))
        return
    iv = f"i_{idx}"
    if isinstance(ft.elem_type, RecordTypeInfo):
        child = ft.elem_type
        cws = wire_size_macro(child.c_type_name)
        rc_name = f"rc_{idx}"
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable(rc_name, "apx_error_t", const=True),
                _C.fn_call(
                    f"unpack_{child.c_type_name}",
                    [f"&buf[{off}u + ({iv} * {cws})]", cws, f"&{dst_expr}[{iv}]"],
                ),
            ),
            _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
        ])
        body.append(_C.for_loop(f"size_t {iv} = 0u", f"{iv} < {ft.len_macro}", f"++{iv}", loop_body))
        return
    elem = ft.elem_type
    stride = elem.wire_spec.wire_size
    off_expr = f"{off}u + {iv}" if stride == 1 else f"{off}u + ({iv} * {stride}u)"
    loop_body = _C.sequence([
        _C.statement(_C.assignment(f"{dst_expr}[{iv}]", unpack_scalar_at_offset_expr("buf", off_expr, elem))),
    ])
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition(f"{dst_expr}[{iv}]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    body.append(_C.for_loop(f"size_t {iv} = 0u", f"{iv} < {ft.len_macro}", f"++{iv}", loop_body))


def _append_unpack_record_dynamic_array(
    body: cfile.core.Sequence,
    dst_expr: str,
    off: int,
    ft: DynamicArrayTypeInfo,
    idx: int,
) -> None:
    prefix = ft.length_prefix
    payload_off = off + prefix.byte_size
    df = ft.data_field_name
    len_var = f"len_{idx}"
    body.extend(_C.sequence([
        _C.declaration_statement(
            _C.variable(len_var, prefix.c_type, const=True),
            unpack_length_prefix_expr("buf", f"{off}u", prefix),
        ),
        _C.if_statement(
            f"{len_var} > {ft.len_macro}",
            _C.sequence([_C.return_statement("APX_VALUE_LENGTH_ERROR")]),
        ),
        _C.statement(_C.assignment(f"{dst_expr}.length", len_var)),
    ]))
    if ft.is_byte_array:
        body.append(
            _C.if_statement(
                f"{len_var} > 0u",
                _C.sequence([
                    _C.statement(_C.fn_call("memcpy", [f"&{dst_expr}.{df}[0]", f"&buf[{payload_off}u]", len_var]))
                ]),
            )
        )
        return
    iv = f"i_{idx}"
    if isinstance(ft.elem_type, RecordTypeInfo):
        child = ft.elem_type
        cws = wire_size_macro(child.c_type_name)
        rc_name = f"rc_{idx}"
        loop_body = _C.sequence([
            _C.declaration_statement(
                _C.variable(rc_name, "apx_error_t", const=True),
                _C.fn_call(
                    f"unpack_{child.c_type_name}",
                    [f"&buf[{payload_off}u + ((size_t){iv} * {cws})]", cws, f"&{dst_expr}.{df}[{iv}]"],
                ),
            ),
            _C.if_statement(f"{rc_name} != APX_NO_ERROR", _C.sequence([_C.return_statement(rc_name)])),
        ])
        body.append(_C.for_loop(f"{prefix.c_type} {iv} = 0u", f"{iv} < {len_var}", f"++{iv}", loop_body))
        return
    elem = ft.elem_type
    stride = elem.wire_spec.wire_size
    off_expr = (
        f"{payload_off}u + (size_t){iv}"
        if stride == 1
        else f"{payload_off}u + ((size_t){iv} * {stride}u)"
    )
    loop_body = _C.sequence([
        _C.statement(_C.assignment(f"{dst_expr}.{df}[{iv}]", unpack_scalar_at_offset_expr("buf", off_expr, elem))),
    ])
    if elem.limits is not None and elem.limits.needs_runtime_check:
        loop_body.append(
            _C.if_statement(
                build_range_condition(f"{dst_expr}.{df}[{iv}]", elem.limits),
                _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
            )
        )
    body.append(_C.for_loop(f"{prefix.c_type} {iv} = 0u", f"{iv} < {len_var}", f"++{iv}", loop_body))
