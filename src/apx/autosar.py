"""AUTOSAR Software Component (SWC) to APX IDL v1.3 node importer.

Bridges :class:`autosar.xml.Workspace` and :class:`autosar.model.ComponentModel`
into finalized :class:`apx.model.Node` instances ready for serialization with
:class:`apx.Writer`, static C code generation with :class:`apx.NodeGenerator`,
or live execution with :class:`apx.Client`.
"""
from __future__ import annotations

from collections.abc import Sequence
import json
import math
import re
from typing import Any
import warnings

import autosar.model as ar_model
import autosar.model.element as rte_element
import autosar.xml as ar_xml
import autosar.xml.base as ar_base
import autosar.xml.element as ar_element
import autosar.xml.enumeration as ar_enum

import apx.model as apx_model
from apx.parser.node import NodeParser

_VALID_NODE_NAME_RE = re.compile(r"^\w+$")

_PLATFORM_SCALAR_NAMES = frozenset({
    "boolean",
    "bool",
    "char",
    "uint8",
    "uint16",
    "uint32",
    "uint64",
    "sint8",
    "sint16",
    "sint32",
    "sint64",
    "uint8_t",
    "uint16_t",
    "uint32_t",
    "uint64_t",
    "int8_t",
    "int16_t",
    "int32_t",
    "int64_t",
})

_NATURAL_INT_BOUNDS: dict[str, tuple[int, int]] = {
    "C": (0, 255),
    "S": (0, 65535),
    "L": (0, 4294967295),
    "Q": (0, 18446744073709551615),
    "c": (-128, 127),
    "s": (-32768, 32767),
    "l": (-2147483648, 2147483647),
    "q": (-9223372036854775808, 9223372036854775807),
    "b": (0, 1),
}

_UNSIGNED_SIZE_TO_CODE: dict[int, str] = {8: "C", 16: "S", 32: "L", 64: "Q"}
_SIGNED_SIZE_TO_CODE: dict[int, str] = {8: "c", 16: "s", 32: "l", 64: "q"}

_NATIVE_DECL_TO_CODE: dict[str, str] = {
    "bool": "b",
    "boolean": "b",
    "char": "a",
    "uint8": "C",
    "uint8_t": "C",
    "unsigned char": "C",
    "uint16": "S",
    "uint16_t": "S",
    "unsigned short": "S",
    "uint32": "L",
    "uint32_t": "L",
    "unsigned int": "L",
    "unsigned long": "L",
    "uint64": "Q",
    "uint64_t": "Q",
    "unsigned long long": "Q",
    "sint8": "c",
    "int8_t": "c",
    "signed char": "c",
    "sint16": "s",
    "int16_t": "s",
    "short": "s",
    "signed short": "s",
    "sint32": "l",
    "int32_t": "l",
    "int": "l",
    "signed int": "l",
    "long": "l",
    "sint64": "q",
    "int64_t": "q",
    "long long": "q",
}


def _to_exact_int(value: int | float | None) -> int | None:
    """Convert an exact integer (or integral float) to ``int``, else return ``None``."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _base_type_to_apx_code(base_type: rte_element.BaseType) -> str:
    """Map an AUTOSAR :class:`~autosar.model.element.BaseType` to an APX IDL v1.3 type code."""
    encoding = str(base_type.encoding).upper() if base_type.encoding is not None else ""
    native = (base_type.native_declaration or "").strip()
    size = base_type.size

    if encoding == str(ar_enum.BaseTypeEncoding.IEEE754).upper():
        raise NotImplementedError(
            f"Floating-point BaseType '{base_type.name}' is not supported by APX IDL v1.3"
        )
    if encoding == str(ar_enum.BaseTypeEncoding.BOOLEAN).upper() or native in ("bool", "boolean"):
        return "b"
    if encoding == "UTF-8":
        return "A"
    if encoding in ("ISO-8859-1", "ASCII", "LATIN-1") or native == "char":
        return "a"
    if encoding == str(ar_enum.BaseTypeEncoding.UNSIGNED).upper() and size in _UNSIGNED_SIZE_TO_CODE:
        return _UNSIGNED_SIZE_TO_CODE[size]
    if encoding == str(ar_enum.BaseTypeEncoding.TWOS_COMPLEMENT).upper() and size in _SIGNED_SIZE_TO_CODE:
        return _SIGNED_SIZE_TO_CODE[size]
    if native in _NATIVE_DECL_TO_CODE:
        return _NATIVE_DECL_TO_CODE[native]
    raise NotImplementedError(
        f"Unsupported AUTOSAR BaseType '{base_type.name}' "
        f"(encoding={base_type.encoding!r}, size={size!r}, native={native!r})"
    )


def _format_string_literal(text: str) -> str:
    """Format a Python string as a valid RFC 8259 JSON / APX IDL v1.3 string literal."""
    return json.dumps(text, ensure_ascii=False)


def _format_value_tables(entries: Sequence[ar_model.ValueTableEntry]) -> list[str]:
    """Convert AUTOSAR ``ValueTableEntry`` items into compact APX ``VT(...)`` clauses."""
    valid_entries = [e for e in entries if e.mask is None and (e.symbol or e.label)]
    if not valid_entries:
        return []
    ordered = sorted(valid_entries, key=lambda item: (item.lower_limit, item.upper_limit))
    clauses: list[str] = []
    idx = 0
    while idx < len(ordered):
        entry = ordered[idx]
        text = entry.symbol or entry.label
        if entry.lower_limit != entry.upper_limit:
            clauses.append(
                f"VT({entry.lower_limit}, {entry.upper_limit}, {_format_string_literal(text)})"
            )
            idx += 1
            continue

        # Merge contiguous point entries (lower == upper) into one VT(...) clause.
        start_val = entry.lower_limit
        labels = [text]
        expected_next = start_val + 1
        idx += 1
        while idx < len(ordered):
            nxt = ordered[idx]
            if nxt.lower_limit == nxt.upper_limit and nxt.lower_limit == expected_next:
                labels.append(nxt.symbol or nxt.label)
                expected_next += 1
                idx += 1
            else:
                break

        quoted = ", ".join(_format_string_literal(lbl) for lbl in labels)
        if start_val == 0 and len(labels) > 1:
            clauses.append(f"VT({quoted})")
        elif start_val == 0 and len(labels) == 1:
            clauses.append(f"VT({quoted})")
        else:
            clauses.append(f"VT({start_val}, {quoted})")
    return clauses


def _format_rational_scales(
    scales: Sequence[ar_model.RationalScalingInfo],
    *,
    fallback_bounds: tuple[int, int] | None,
) -> list[str]:
    """Convert AUTOSAR ``RationalScalingInfo`` items into APX ``RS(...)`` clauses."""
    clauses: list[str] = []
    for scale in scales:
        lower = scale.lower_limit
        upper = scale.upper_limit
        if lower is None or upper is None:
            if fallback_bounds is None:
                continue
            lower = fallback_bounds[0] if lower is None else lower
            upper = fallback_bounds[1] if upper is None else upper
        offset_val = scale.offset
        if isinstance(offset_val, float) and offset_val.is_integer():
            offset_str = str(int(offset_val))
        else:
            offset_str = str(offset_val)
        unit_str = _format_string_literal(scale.unit or "")
        clauses.append(
            f"RS({lower}, {upper}, {offset_str}, {scale.numerator}, {scale.denominator}, {unit_str})"
        )
    return clauses


class _SwcApxBuilder:
    """Internal stateful converter translating a :class:`ComponentModel` into APX/1.3 IDL."""

    def __init__(self, component_model: ar_model.ComponentModel, *, strict: bool = False) -> None:
        self._model = component_model
        self._strict = strict
        self._type_defs: dict[str, str] = {}
        self._type_order: list[str] = []
        self._provide_lines: list[str] = []
        self._require_lines: list[str] = []

    def _register_type(self, name: str, declaration: str) -> str:
        existing = self._type_defs.get(name)
        if existing is None:
            self._type_defs[name] = declaration
            self._type_order.append(name)
            return name
        if existing != declaration:
            raise ValueError(
                f"Conflicting APX DataType definition for '{name}': '{existing}' vs '{declaration}'"
            )
        return name

    def _resolve_scalar_bounds(
        self,
        type_char: str,
        impl_type: rte_element.ImplementationType,
        app_type: ar_element.ApplicationDataType | None,
    ) -> tuple[int, int] | None:
        if type_char not in _NATURAL_INT_BOUNDS or type_char == "b":
            return None
        raw_lo, raw_hi = self._model.get_type_limits(impl_type, app_type)
        lo = _to_exact_int(raw_lo)
        hi = _to_exact_int(raw_hi)
        if lo is None and hi is None:
            return None
        nat_lo, nat_hi = _NATURAL_INT_BOUNDS[type_char]
        return (nat_lo if lo is None else lo, nat_hi if hi is None else hi)

    def _build_type_attributes(
        self,
        type_char: str | None,
        bounds: tuple[int, int] | None,
        impl_type: rte_element.ImplementationType,
        app_type: ar_element.ApplicationDataType | None,
    ) -> str:
        resolved_cm = self._model.get_type_compu_method(impl_type, app_type)
        if resolved_cm is None:
            return ""
        fallback_bounds = bounds
        if fallback_bounds is None and type_char is not None:
            fallback_bounds = _NATURAL_INT_BOUNDS.get(type_char)
        parts: list[str] = []
        parts.extend(_format_rational_scales(resolved_cm.rational_scales, fallback_bounds=fallback_bounds))
        parts.extend(_format_value_tables(resolved_cm.value_table))
        return ", ".join(parts)

    def _is_bare_platform_scalar(
        self,
        impl_type: rte_element.ImplementationType,
        bounds: tuple[int, int] | None,
        attr_str: str,
    ) -> bool:
        return (
            isinstance(impl_type, rte_element.ScalarType)
            and impl_type.name in _PLATFORM_SCALAR_NAMES
            and bounds is None
            and not attr_str
        )

    def _choose_type_name(
        self,
        impl_type: rte_element.ImplementationType,
        app_type: ar_element.ApplicationDataType | None,
        declaration_body: str,
    ) -> str:
        if app_type is not None:
            if isinstance(impl_type, rte_element.ScalarType) and impl_type.name in _PLATFORM_SCALAR_NAMES:
                return app_type.name
            existing = self._type_defs.get(impl_type.name)
            if existing is not None and existing != f'T"{impl_type.name}"{declaration_body}':
                return app_type.name
        return impl_type.name

    def _is_vsa_wrapper_record(self, rec_type: rte_element.RecordType) -> rte_element.ArrayType | None:
        """Detect AUTOSAR VSA_LINEAR 2-field wrapper struct ``{size_field, variable_array}``."""
        if not rec_type.dynamic_array_size_profile or len(rec_type.sub_elements) != 2:
            return None
        first = rec_type.sub_elements[0].data_type
        second = rec_type.sub_elements[1].data_type
        if first is None or second is None:
            return None
        first_resolved = first.resolve()
        second_resolved = second.resolve()
        if (
            isinstance(first_resolved, rte_element.ScalarType)
            and isinstance(second_resolved, rte_element.ArrayType)
            and second_resolved.is_variable_size
        ):
            return second_resolved
        return None

    def _convert_type(
        self,
        impl_type: rte_element.ImplementationType,
        app_type: ar_element.ApplicationDataType | None = None,
    ) -> str:
        """Convert an ``ImplementationType`` to an APX data signature (registering ``T`` defs as needed)."""
        if isinstance(impl_type, rte_element.ScalarType):
            type_char = _base_type_to_apx_code(impl_type.base_type)
            bounds = self._resolve_scalar_bounds(type_char, impl_type, app_type)
            attr_str = self._build_type_attributes(type_char, bounds, impl_type, app_type)
            sig = f"{type_char}({bounds[0]},{bounds[1]})" if bounds is not None else type_char
            if app_type is None and self._is_bare_platform_scalar(impl_type, bounds, attr_str):
                return sig
            if app_type is not None and self._is_bare_platform_scalar(impl_type, bounds, attr_str):
                # Bare primitive mapped from an ApplicationDataType with no limits/CompuMethod
                return sig
            body = f"{sig}:{attr_str}" if attr_str else sig
            type_name = self._choose_type_name(impl_type, app_type, body)
            self._register_type(type_name, f'T"{type_name}"{body}')
            return f'T["{type_name}"]'

        if isinstance(impl_type, rte_element.RefType):
            concrete = impl_type.resolve()
            if isinstance(concrete, rte_element.ScalarType):
                type_char = _base_type_to_apx_code(concrete.base_type)
                bounds = self._resolve_scalar_bounds(type_char, impl_type, app_type)
                attr_str = self._build_type_attributes(type_char, bounds, impl_type, app_type)
                sig = f"{type_char}({bounds[0]},{bounds[1]})" if bounds is not None else type_char
                body = f"{sig}:{attr_str}" if attr_str else sig
                type_name = self._choose_type_name(impl_type, app_type, body)
                self._register_type(type_name, f'T"{type_name}"{body}')
                return f'T["{type_name}"]'
            target_sig = self._convert_type(impl_type.impl_type, None)
            attr_str = self._build_type_attributes(None, None, impl_type, app_type)
            body = f"{target_sig}:{attr_str}" if attr_str else target_sig
            type_name = self._choose_type_name(impl_type, app_type, body)
            self._register_type(type_name, f'T"{type_name}"{body}')
            return f'T["{type_name}"]'

        if isinstance(impl_type, rte_element.ArrayType):
            return self._convert_array_type(impl_type, app_type)

        if isinstance(impl_type, rte_element.RecordType):
            return self._convert_record_type(impl_type, app_type)

        raise NotImplementedError(
            f"AUTOSAR ImplementationType '{impl_type.name}' ({type(impl_type).__name__}) "
            f"is not supported by APX IDL v1.3"
        )

    def _convert_inline_type(self, impl_type: rte_element.ImplementationType) -> str:
        """Convert an inline array-element or record-member type without registering synthetic ``T`` defs."""
        if isinstance(impl_type, rte_element.RefType):
            return self._convert_type(impl_type.impl_type, None)
        if isinstance(impl_type, rte_element.ScalarType):
            type_char = _base_type_to_apx_code(impl_type.base_type)
            bounds = self._resolve_scalar_bounds(type_char, impl_type, None)
            return f"{type_char}({bounds[0]},{bounds[1]})" if bounds is not None else type_char
        if isinstance(impl_type, rte_element.ArrayType):
            if len(impl_type.dimensions) != 1 or impl_type.element_type is None:
                raise NotImplementedError(
                    f"Multi-dimensional inline ArrayType '{impl_type.name}' {impl_type.dimensions} "
                    f"is not supported by APX IDL v1.3"
                )
            elem_sig = self._convert_inline_type(impl_type.element_type)
            suffix = f"[{impl_type.dimensions[0]}*]" if impl_type.is_variable_size else f"[{impl_type.dimensions[0]}]"
            return f"{elem_sig}{suffix}"
        if isinstance(impl_type, rte_element.RecordType):
            field_parts: list[str] = []
            for member in impl_type.sub_elements:
                if not member.name or member.data_type is None:
                    raise ValueError(f"RecordType '{impl_type.name}' contains an incomplete member")
                field_parts.append(f'"{member.name}"{self._convert_inline_type(member.data_type)}')
            return "{" + "".join(field_parts) + "}"
        raise NotImplementedError(
            f"Unsupported inline ImplementationType '{impl_type.name}' ({type(impl_type).__name__})"
        )

    def _convert_array_type(
        self,
        array_type: rte_element.ArrayType,
        app_type: ar_element.ApplicationDataType | None,
    ) -> str:
        if len(array_type.dimensions) != 1:
            raise NotImplementedError(
                f"Multi-dimensional ArrayType '{array_type.name}' {array_type.dimensions} "
                f"is not supported by APX IDL v1.3"
            )
        elem_type = array_type.element_type
        if elem_type is None:
            raise ValueError(f"ArrayType '{array_type.name}' has no resolved element type")
        elem_sig = self._convert_inline_type(elem_type)
        arr_len = array_type.dimensions[0]
        suffix = f"[{arr_len}*]" if array_type.is_variable_size else f"[{arr_len}]"
        sig = f"{elem_sig}{suffix}"
        attr_str = self._build_type_attributes(None, None, array_type, app_type)
        body = f"{sig}:{attr_str}" if attr_str else sig
        type_name = self._choose_type_name(array_type, app_type, body)
        self._register_type(type_name, f'T"{type_name}"{body}')
        return f'T["{type_name}"]'

    def _convert_record_type(
        self,
        rec_type: rte_element.RecordType,
        app_type: ar_element.ApplicationDataType | None,
    ) -> str:
        vsa_array = self._is_vsa_wrapper_record(rec_type)
        if vsa_array is not None:
            elem_type = vsa_array.element_type
            if elem_type is None:
                raise ValueError(f"VSA RecordType '{rec_type.name}' has no array element type")
            elem_sig = self._convert_inline_type(elem_type)
            sig = f"{elem_sig}[{vsa_array.dimensions[0]}*]"
            type_name = self._choose_type_name(rec_type, app_type, sig)
            self._register_type(type_name, f'T"{type_name}"{sig}')
            return f'T["{type_name}"]'

        field_parts: list[str] = []
        for member in rec_type.sub_elements:
            if not member.name or member.data_type is None:
                raise ValueError(f"RecordType '{rec_type.name}' contains an incomplete member")
            member_sig = self._convert_inline_type(member.data_type)
            field_parts.append(f'"{member.name}"{member_sig}')
        sig = "{" + "".join(field_parts) + "}"
        type_name = self._choose_type_name(rec_type, app_type, sig)
        self._register_type(type_name, f'T"{type_name}"{sig}')
        return f'T["{type_name}"]'

    def _format_init_for_type(
        self,
        value: Any,
        impl_type: rte_element.ImplementationType,
    ) -> str:
        """Format an evaluated Python init value according to ``impl_type`` for APX IDL v1.3."""
        concrete = impl_type.resolve()
        if isinstance(concrete, rte_element.ScalarType):
            type_char = _base_type_to_apx_code(concrete.base_type)
            if type_char == "b":
                return "true" if bool(value) else "false"
            if type_char in ("a", "A") and isinstance(value, str):
                return _format_string_literal(value)
            int_val = _to_exact_int(value)
            if int_val is None:
                raise ValueError(f"Expected integer init value for scalar '{impl_type.name}', got {value!r}")
            return str(int_val)

        if isinstance(concrete, rte_element.ArrayType):
            return self._format_array_init(value, concrete)

        if isinstance(concrete, rte_element.RecordType):
            vsa_array = self._is_vsa_wrapper_record(concrete)
            if vsa_array is not None:
                return self._format_vsa_init(value, concrete, vsa_array)
            return self._format_record_init(value, concrete)

        raise NotImplementedError(f"Unsupported init value target type: {type(concrete).__name__}")

    def _format_vsa_init(
        self,
        value: Any,
        rec_type: rte_element.RecordType,
        vsa_array: rte_element.ArrayType,
    ) -> str:
        payload_val = value
        if isinstance(value, dict) and len(rec_type.sub_elements) == 2:
            payload_name = rec_type.sub_elements[1].name
            payload_val = value.get(payload_name, []) if payload_name else []
        elif isinstance(value, list) and len(value) == 2:
            payload_val = value[1]
        return self._format_array_init(payload_val, vsa_array)

    def _format_array_init(self, value: Any, array_type: rte_element.ArrayType) -> str:
        elem_type = array_type.element_type
        assert elem_type is not None
        elem_concrete = elem_type.resolve()
        is_char_array = (
            isinstance(elem_concrete, rte_element.ScalarType)
            and _base_type_to_apx_code(elem_concrete.base_type) in ("a", "A")
        )
        if is_char_array:
            if isinstance(value, str):
                return _format_string_literal(value)
            if isinstance(value, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in value):
                encoding = "utf-8" if _base_type_to_apx_code(elem_concrete.base_type) == "A" else "latin-1"
                text = bytes(value).rstrip(b"\x00").decode(encoding)
                return _format_string_literal(text)
            if value == []:
                return '""'

        if array_type.is_variable_size:
            if value in ([], ()):
                return "{}"
            raise NotImplementedError(
                f"Non-empty initializer {value!r} for dynamic array '{array_type.name}' "
                f"is not supported by APX IDL v1.3"
            )

        if not isinstance(value, (list, tuple)):
            raise ValueError(f"Expected sequence init value for array '{array_type.name}', got {value!r}")
        items = [self._format_init_for_type(item, elem_type) for item in value]
        return "{" + ", ".join(items) + "}"

    def _format_record_init(self, value: Any, rec_type: rte_element.RecordType) -> str:
        if isinstance(value, dict):
            ordered_items: list[str] = []
            for member in rec_type.sub_elements:
                if member.name is None or member.data_type is None:
                    raise ValueError(f"Incomplete member in RecordType '{rec_type.name}'")
                if member.name not in value:
                    raise ValueError(
                        f"Missing field '{member.name}' in init value for RecordType '{rec_type.name}'"
                    )
                ordered_items.append(self._format_init_for_type(value[member.name], member.data_type))
            return "{" + ", ".join(ordered_items) + "}"
        if isinstance(value, (list, tuple)):
            if len(value) != len(rec_type.sub_elements):
                raise ValueError(
                    f"Init value length {len(value)} does not match RecordType '{rec_type.name}' "
                    f"field count {len(rec_type.sub_elements)}"
                )
            items = []
            for member, item in zip(rec_type.sub_elements, value):
                assert member.data_type is not None
                items.append(self._format_init_for_type(item, member.data_type))
            return "{" + ", ".join(items) + "}"
        raise ValueError(f"Expected dict or list init value for RecordType '{rec_type.name}', got {value!r}")

    def _handle_unsupported(self, message: str) -> None:
        if self._strict:
            raise NotImplementedError(message)
        warnings.warn(message, UserWarning, stacklevel=3)

    def build(self, *, name: str | None = None, mirror: bool = False, sort: bool = True) -> apx_model.Node:
        """Build and finalize the resulting :class:`apx.model.Node`."""
        node_name = self._model.name if name is None else name
        if not isinstance(node_name, str) or not _VALID_NODE_NAME_RE.match(node_name):
            raise ValueError(f"Invalid APX node name: {node_name!r}")

        for port in self._model.ports:
            if port.interface_kind != "SENDER_RECEIVER":
                self._handle_unsupported(
                    f"Skipping port '{port.name}' with unsupported interface kind '{port.interface_kind}'"
                )
                continue
            if port.direction not in ("PROVIDE", "REQUIRE"):
                self._handle_unsupported(
                    f"Skipping port '{port.name}' with unsupported direction '{port.direction}'"
                )
                continue
            if not port.data_elements:
                continue

            multi_element = len(port.data_elements) > 1
            for data_elem in port.data_elements:
                if data_elem.is_queued:
                    self._handle_unsupported(
                        f"Skipping queued port '{port.name}.{data_elem.name}' "
                        f"(queued ports are not yet enabled in APX SWC import)"
                    )
                    continue

                apx_port_name = f"{port.name}_{data_elem.name}" if multi_element else port.name
                sig = self._convert_type(data_elem.impl_type, data_elem.app_type)

                init_suffix = ""
                if data_elem.init_value is not None:
                    evaluated = self._model.evaluate_init_value(data_elem)
                    if evaluated is not None:
                        formatted_init = self._format_init_for_type(evaluated, data_elem.impl_type)
                        init_suffix = f":={formatted_init}"

                is_provide = port.direction == "PROVIDE"
                if mirror:
                    is_provide = not is_provide
                prefix = "P" if is_provide else "R"
                line = f'{prefix}"{apx_port_name}"{sig}{init_suffix}'
                if is_provide:
                    self._provide_lines.append(line)
                else:
                    self._require_lines.append(line)

        type_lines = [self._type_defs[tname] for tname in self._type_order]
        apx_lines = ["APX/1.3", f'N"{node_name}"', *type_lines, *self._provide_lines, *self._require_lines]
        apx_text = "\n".join(apx_lines) + "\n"
        return NodeParser().loads(apx_text, sort=sort)


def from_component_model(
    component_model: ar_model.ComponentModel,
    *,
    name: str | None = None,
    mirror: bool = False,
    sort: bool = True,
    strict: bool = False,
) -> apx_model.Node:
    """Convert an :class:`autosar.model.ComponentModel` into a finalized :class:`apx.model.Node`.

    Maps ``SenderReceiverInterface`` provide and require ports into APX IDL v1.3
    ports using resolved ``ImplementationDataType`` definitions, ``DataConstraint``
    limits, ``CompuMethod`` scaling/value-tables (``RS`` / ``VT``), and evaluated
    scalar or composite ``initValue`` attributes.

    Single-element ``SenderReceiverInterface`` ports keep their AUTOSAR port
    name (``<PortName>``). Multi-element ``SenderReceiverInterface`` ports are
    expanded into independent APX ports named ``<PortName>_<ElementName>``.

    Args:
        component_model: Resolved :class:`autosar.model.ComponentModel`.
        name: Optional override for the resulting APX node name. Defaults to
            ``component_model.name``.
        mirror: If ``True``, invert provide and require port directions.
            Defaults to ``False``.
        sort: Whether to sort data types and ports alphabetically during
            finalization. Defaults to ``True``.
        strict: If ``True``, raise :class:`NotImplementedError` when encountering
            unsupported port kinds (such as ``ClientServerInterface``,
            ``ModeSwitchInterface``, ``ParameterInterface``, or queued SR ports).
            When ``False`` (default), unsupported ports are skipped with a warning.

    Returns:
        A finalized :class:`apx.model.Node`.
    """
    return _SwcApxBuilder(component_model, strict=strict).build(name=name, mirror=mirror, sort=sort)


def import_swc(
    workspace: ar_xml.Workspace,
    swc_ref: str | ar_base.BaseRef | None,
    *,
    name: str | None = None,
    mirror: bool = False,
    sort: bool = True,
    data_type_mapping_refs: (
        str | ar_base.BaseRef | Sequence[str | ar_base.BaseRef | None] | None
    ) = None,
    strict: bool = False,
) -> apx_model.Node:
    """Import an AUTOSAR AtomicSoftwareComponentType from a workspace as an APX node.

    Resolves ``swc_ref`` in ``workspace`` via :class:`autosar.model.ComponentModel`
    and converts its ``SenderReceiverInterface`` ports and referenced data types
    into a finalized :class:`apx.model.Node`.

    Args:
        workspace: Populated :class:`autosar.xml.Workspace` containing the SWC,
            its port interfaces, data types, and optional ``DataTypeMappingSet``.
        swc_ref: Reference path string (for example ``"/ComponentTypes/MySwc"``)
            or an :class:`~autosar.xml.base.BaseRef` wrapper returned by
            ``swc.ref()``.
        name: Optional override for the APX node name. Defaults to the SWC name.
        mirror: If ``True``, invert provide and require port directions.
            Defaults to ``False``.
        sort: Whether to sort data types and ports alphabetically during
            finalization. Defaults to ``True``.
        data_type_mapping_refs: Optional ``DataTypeMappingSet`` reference(s)
            forwarded to :meth:`autosar.model.ComponentModel.from_xml` when the
            SWC does not attach mappings via ``SwcInternalBehavior``.
        strict: If ``True``, raise :class:`NotImplementedError` on unsupported
            port kinds instead of skipping them with a warning. Defaults to
            ``False``.

    Returns:
        A finalized :class:`apx.model.Node`.

    Raises:
        ValueError: If ``swc_ref`` is ``None``, not found in ``workspace``, or
            does not reference an :class:`~autosar.xml.element.AtomicSoftwareComponentType`.
    """
    if swc_ref is None:
        raise ValueError("swc_ref must not be None (ensure the SWC has been added to a workspace package)")
    ref_str = str(swc_ref)
    element = workspace.find(ref_str)
    if element is None:
        raise ValueError(f"AUTOSAR element not found in workspace: '{ref_str}'")
    if not isinstance(element, ar_element.AtomicSoftwareComponentType):
        raise ValueError(
            f"Expected AtomicSoftwareComponentType at '{ref_str}', got {type(element).__name__}"
        )
    resolved_mapping_refs: str | ar_base.BaseRef | list[str | ar_base.BaseRef] | None
    if data_type_mapping_refs is None or isinstance(data_type_mapping_refs, (str, ar_base.BaseRef)):
        resolved_mapping_refs = data_type_mapping_refs
    else:
        cleaned_refs: list[str | ar_base.BaseRef] = []
        for item in data_type_mapping_refs:
            if item is None:
                raise ValueError(
                    "data_type_mapping_refs must not contain None "
                    "(ensure each DataTypeMappingSet has been added to a workspace package)"
                )
            cleaned_refs.append(item)
        resolved_mapping_refs = cleaned_refs
    comp_model = ar_model.ComponentModel.from_xml(
        workspace,
        element,
        data_type_mapping_refs=resolved_mapping_refs,
    )
    return from_component_model(comp_model, name=name, mirror=mirror, sort=sort, strict=strict)


__all__ = [
    "from_component_model",
    "import_swc",
]
