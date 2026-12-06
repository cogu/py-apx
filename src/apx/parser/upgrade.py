"""APX IDL v1.2 detection, compatibility inspection, and v1.3 upgrade helpers."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import apx.base as apx_base
import apx.model as apx_model


@dataclass(frozen=True)
class UpgradeIssue:
    """Single compatibility finding encountered when inspecting an APX/1.2 node.

    Attributes:
        kind: Machine-readable finding category (for example
            ``"legacy_int64_typecode"``, ``"utf8_char_init"``, or
            ``"utf8_char_init_too_long"``).
        location: Human-readable location within the node (for example
            ``"Port 'Message'"`` or ``"Type 'Frame' field 'label'"``).
        message: Detailed explanation and suggested fix.
        line_number: Optional 1-based source line number where the finding
            occurred.
    """

    kind: str
    location: str
    message: str
    line_number: int | None = None


@dataclass(frozen=True)
class UpgradeReport:
    """Summary of APX/1.2 to APX/1.3 compatibility inspection and upgrade actions.

    Attributes:
        source_version: Detected ``(major, minor)`` APX IDL version tuple.
        is_v12: ``True`` if the input document declared ``APX/1.2``.
        can_auto_upgrade: ``True`` if the node can be upgraded automatically to
            ``APX/1.3`` without manual edits.
        issues: Tuple of :class:`UpgradeIssue` findings discovered during
            inspection.
        upgraded_locations: Tuple of location strings where ``a`` (ASCII char)
            was or would be upgraded to ``A`` (UTF-8 char8).
    """

    source_version: tuple[int, int]
    is_v12: bool
    can_auto_upgrade: bool
    issues: tuple[UpgradeIssue, ...] = ()
    upgraded_locations: tuple[str, ...] = ()

    def format_message(self) -> str:
        """Format an actionable, human-readable migration recommendation.

        Returns:
            Multi-line summary listing any compatibility findings and
            recommended next steps.
        """
        if not self.is_v12:
            major, minor = self.source_version
            return f"Node is already APX/{major}.{minor}; no upgrade required."

        lines = [
            "Legacy APX/1.2 node definition detected. py-apx targets APX/1.3.",
        ]
        if self.issues:
            lines.append("Compatibility findings:")
            for issue in self.issues:
                line_prefix = f"Line {issue.line_number}: " if issue.line_number is not None else ""
                lines.append(f"  - {line_prefix}{issue.message}")
        if self.can_auto_upgrade:
            lines.append(
                "Recommendation: Update the header from 'APX/1.2' to 'APX/1.3'"
                + (" (and replace 'a' with 'A' where noted above)" if self.upgraded_locations else "")
                + " and try again, or enable automatic upgrade (auto_upgrade=True / --upgrade-v12)."
            )
        else:
            lines.append(
                "Automatic upgrade is not possible until the issues above are resolved manually."
            )
        return "\n".join(lines)


def _has_non_ascii(text: str) -> bool:
    """Return True if ``text`` contains any non-ASCII character (code point > 127)."""
    return any(ord(ch) > 127 for ch in text)


def _resolve_raw_element(elem: apx_model.DataElement | None) -> apx_model.DataElement | None:
    """Follow TYPE_REF_PTR indirections to the underlying concrete DataElement."""
    current = elem
    seen: set[int] = set()
    while current is not None and current.type_code == apx_base.TypeCode.TYPE_REF_PTR:
        if id(current) in seen:
            break
        seen.add(id(current))
        if isinstance(current.typeref, apx_model.DataType):
            current = current.typeref.data_element
        else:
            break
    return current


def _collect_legacy_u_issues(
    elem: apx_model.DataElement | None,
    location: str,
    line_number: int | None,
    issues: list[UpgradeIssue],
) -> None:
    """Detect legacy APX/1.2 `u`/`U` type codes (64-bit ints in v1.2, reserved char16/32 in v1.3)."""
    if elem is None:
        return
    if elem.type_code in (apx_base.TypeCode.CHAR16, apx_base.TypeCode.CHAR32):
        code_char = "u" if elem.type_code == apx_base.TypeCode.CHAR16 else "U"
        replacement = "q" if code_char == "u" else "Q"
        issues.append(
            UpgradeIssue(
                kind="legacy_int64_typecode",
                location=location,
                line_number=line_number,
                message=(
                    f"{location} uses APX/1.2 type code '{code_char}' (64-bit integer in v1.2, "
                    f"reassigned in v1.3); replace '{code_char}' with '{replacement}'."
                ),
            )
        )
    if elem.type_code == apx_base.TypeCode.RECORD and elem.elements is not None:
        for child in elem.elements:
            child_loc = f"{location} field '{child.name}'"
            _collect_legacy_u_issues(child, child_loc, line_number, issues)


@dataclass
class _InspectionContext:
    """Mutable accumulator passed through recursive v1.2 inspection."""

    apply_changes: bool
    issues: list[UpgradeIssue]
    upgraded_locations: list[str]
    has_blocking_error: bool = False


def _inspect_record_fields(
    raw_children: list[apx_model.DataElement] | None,
    eff_children: list[apx_model.DataElement],
    record_init: list[Any],
    location: str,
    *,
    line_number: int | None,
    ctx: _InspectionContext,
) -> None:
    """Inspect a single record initializer list against its child elements."""
    for idx, child_eff in enumerate(eff_children):
        if idx >= len(record_init):
            break
        child_raw = raw_children[idx] if raw_children and idx < len(raw_children) else None
        _inspect_char_init(
            child_raw,
            child_eff,
            record_init[idx],
            f"{location} field '{child_eff.name}'",
            line_number=line_number,
            ctx=ctx,
        )


def _inspect_char_init(
    raw_elem: apx_model.DataElement | None,
    eff_elem: apx_model.DataElement | None,
    init_value: Any,
    location: str,
    *,
    line_number: int | None,
    ctx: _InspectionContext,
) -> None:
    """Recursively inspect `a` (CHAR) elements for non-ASCII UTF-8 initializers."""
    if eff_elem is None or init_value is None:
        return

    resolved_raw = _resolve_raw_element(raw_elem)
    if eff_elem.type_code == apx_base.TypeCode.CHAR:
        if not isinstance(init_value, str) or not _has_non_ascii(init_value):
            return
        utf8_len = len(init_value.encode("utf-8"))
        if eff_elem.is_array and eff_elem.array_len is not None and utf8_len > eff_elem.array_len:
            ctx.has_blocking_error = True
            ctx.issues.append(
                UpgradeIssue(
                    kind="utf8_char_init_too_long",
                    location=location,
                    line_number=line_number,
                    message=(
                        f"{location} uses 'a' with UTF-8 initializer {init_value!r} "
                        f"({utf8_len} UTF-8 bytes) which exceeds declared array length {eff_elem.array_len}; "
                        "change 'a' to 'A' and increase the array length."
                    ),
                )
            )
            return

        ctx.upgraded_locations.append(location)
        ctx.issues.append(
            UpgradeIssue(
                kind="utf8_char_init",
                location=location,
                line_number=line_number,
                message=(
                    f"{location} uses type code 'a' with non-ASCII UTF-8 initializer {init_value!r}; "
                    "replace 'a' with 'A' (UTF-8) in APX/1.3."
                ),
            )
        )
        if ctx.apply_changes:
            eff_elem.type_code = apx_base.TypeCode.CHAR8
            if resolved_raw is not None and resolved_raw.type_code == apx_base.TypeCode.CHAR:
                resolved_raw.type_code = apx_base.TypeCode.CHAR8
        return

    if eff_elem.type_code != apx_base.TypeCode.RECORD or eff_elem.elements is None or not isinstance(init_value, list):
        return

    raw_children = (
        resolved_raw.elements
        if resolved_raw is not None and resolved_raw.type_code == apx_base.TypeCode.RECORD
        else None
    )
    if eff_elem.is_array:
        for elem_init in init_value:
            if isinstance(elem_init, list):
                _inspect_record_fields(
                    raw_children, eff_elem.elements, elem_init, location, line_number=line_number, ctx=ctx
                )
    else:
        _inspect_record_fields(
            raw_children, eff_elem.elements, init_value, location, line_number=line_number, ctx=ctx
        )


def upgrade_v12_node(node: apx_model.Node, *, apply_changes: bool = True) -> UpgradeReport:
    """Inspect a parsed APX/1.2 node and optionally upgrade ``a`` to ``A`` in place.

    Checks for legacy APX/1.2 ``u``/``U`` 64-bit integer type codes (which
    require manual replacement with ``q``/``Q``) and non-ASCII UTF-8 string
    initializers on ``a`` (ASCII) elements. The caller must have resolved type
    references and created effective elements on ``node`` prior to calling this
    function, and before deriving final init values.

    Args:
        node: Parsed, unfinalized :class:`apx.model.Node` with resolved type
            references and effective elements.
        apply_changes: When ``True`` (default), mutates compatible ``CHAR``
            (``a``) elements with non-ASCII UTF-8 initializers to ``CHAR8``
            (``A``) in place. Pass ``False`` for read-only inspection.

    Returns:
        An :class:`UpgradeReport` summarizing all findings and upgraded
        locations.
    """
    ctx = _InspectionContext(apply_changes=apply_changes, issues=[], upgraded_locations=[])

    for data_type in node.data_types:
        _collect_legacy_u_issues(
            data_type.data_element,
            f"Type '{data_type.name}'",
            data_type.line_number,
            ctx.issues,
        )

    for port in node.provide_ports + node.require_ports:
        port_loc = f"Port '{port.name}'"
        _collect_legacy_u_issues(port.data_element, port_loc, port.line_number, ctx.issues)
        if port.attributes is not None and port.attributes.has_init_value:
            _inspect_char_init(
                port.data_element,
                port.effective_element,
                port.attributes.init_value,
                port_loc,
                line_number=port.line_number,
                ctx=ctx,
            )

    has_legacy_u = any(issue.kind == "legacy_int64_typecode" for issue in ctx.issues)
    can_auto_upgrade = not has_legacy_u and not ctx.has_blocking_error

    # Deduplicate locations while preserving order
    unique_upgraded = tuple(dict.fromkeys(ctx.upgraded_locations))
    return UpgradeReport(
        source_version=(1, 2),
        is_v12=True,
        can_auto_upgrade=can_auto_upgrade,
        issues=tuple(ctx.issues),
        upgraded_locations=unique_upgraded,
    )
