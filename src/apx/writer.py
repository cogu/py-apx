"""
APX node writer module
"""
# pylint: disable=consider-using-with
from io import StringIO
from pathlib import Path
from typing import TextIO, Any
import apx.base as apx_base
import apx.model as apx_model
from apx.exception import VersionError
from apx.parser.node import NodeParser
from apx.parser.upgrade import UpgradeReport

TYPE_CODE_TO_CHAR: dict[apx_base.TypeCode, str] = {
    apx_base.TypeCode.UINT8: 'C',
    apx_base.TypeCode.UINT16: 'S',
    apx_base.TypeCode.UINT32: 'L',
    apx_base.TypeCode.UINT64: 'Q',
    apx_base.TypeCode.INT8: 'c',
    apx_base.TypeCode.INT16: 's',
    apx_base.TypeCode.INT32: 'l',
    apx_base.TypeCode.INT64: 'q',
    apx_base.TypeCode.CHAR: 'a',
    apx_base.TypeCode.CHAR8: 'A',
    apx_base.TypeCode.CHAR16: 'u',
    apx_base.TypeCode.CHAR32: 'U',
    apx_base.TypeCode.BOOL: 'b',
    apx_base.TypeCode.BYTE: 'B',
}


class Writer:
    """Serializer that writes APX nodes into canonical APX IDL text or ``.apx`` files.

    Accepts either a lightweight builder :class:`~apx.base.Node` or a parsed
    :class:`~apx.model.Node`.

    Args:
        version: Default APX IDL version header to emit (``"APX/1.3"`` or
            ``"APX/1.2"``). Defaults to ``"APX/1.3"``.
        compact: When ``True``, emit numeric type references (``T[0]``) instead
            of named type references (``T["TypeName"]``) even in APX/1.3 output.
            Defaults to ``False``.

    Raises:
        ValueError: If ``version`` is malformed or not ``1.2`` / ``1.3``.

    Example:
        .. code-block:: python

            import apx

            node = apx.Node("Sensor")
            node.append(apx.ProvidePort("Temperature", "s", "=0"))
            apx_text = apx.Writer().write_str(node)
    """

    def __init__(self, version: str = "APX/1.3", compact: bool = False) -> None:
        self.file_path: str | None = None
        self.fh: TextIO | None = None
        self.line_number: int = 0
        self.version: str = version
        self.major_version: int = 1
        self.minor_version: int = 3
        self.compact: bool = compact
        self.node: apx_model.Node | None = None
        self._set_version(version)

    def _str_open(self) -> None:
        self.fh = StringIO()
        self.line_number = 1

    def _open(self, file_path: str) -> None:
        self.fh = open(file_path, 'w', encoding='utf-8', newline='\n')
        self.file_path = file_path
        self.line_number = 1

    def _close(self) -> None:
        if self.fh is not None:
            self.fh.close()
            self.fh = None

    def _add_line(self, text: str) -> None:
        assert self.fh is not None
        if self.line_number > 1:
            self.fh.write('\n')
        self.line_number += 1
        self.fh.write(text)

    def _prepare_node(self, node: apx_model.Node | apx_base.Node) -> apx_model.Node:
        if isinstance(node, apx_base.Node):
            parser = NodeParser()
            model_node = parser.from_base_node(node)
            return model_node
        elif isinstance(node, apx_model.Node):
            if not node.is_finalized:
                result = node.finalize()
                if result != apx_base.NO_ERROR:
                    raise ValueError(f"Failed to finalize model node '{node.name}': {result.name}")
            return node
        else:
            raise TypeError(f"Expected apx.model.Node or apx.base.Node, got {type(node).__name__}")

    def _set_version(self, version: str | tuple[int, int] | None) -> None:
        if version is None:
            version = self.version
        if isinstance(version, tuple):
            self.major_version, self.minor_version = version
        elif isinstance(version, str):
            v_str = version
            if v_str.startswith("APX/"):
                v_str = v_str[4:]
            parts = v_str.split(".")
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                self.major_version = int(parts[0])
                self.minor_version = int(parts[1])
            else:
                raise ValueError(f"Invalid APX version string: '{version}'")
        else:
            raise ValueError(f"Invalid APX version type: {type(version)}")

        if self.major_version != 1 or self.minor_version not in (2, 3):
            raise ValueError(f"Unsupported APX version: {self.major_version}.{self.minor_version}")

    def write_str(self, node: apx_model.Node | apx_base.Node, version: str | None = None,
                  compact: bool | None = None) -> str:
        """Serialize an APX node to an APX IDL text string.

        Args:
            node: Builder :class:`~apx.base.Node` or parsed :class:`~apx.model.Node`.
            version: Optional APX version override (for example ``"APX/1.3"``
                or ``"APX/1.2"``). Defaults to the writer's configured version.
            compact: Optional override for compact numeric type references
                (``T[index]``).

        Returns:
            Serialized APX IDL document text.

        Raises:
            TypeError: If ``node`` is not an :class:`~apx.base.Node` or
                :class:`~apx.model.Node`.
            ValueError: If ``version`` is invalid or node finalization fails.
        """
        self._set_version(version)
        if compact is not None:
            self.compact = compact
        model_node = self._prepare_node(node)
        self.node = model_node
        self._str_open()
        self._write_apx_node(model_node)
        assert isinstance(self.fh, StringIO)
        return self.fh.getvalue()

    def write_file(self, node: apx_model.Node | apx_base.Node, file_path: str,
                   version: str | None = None, compact: bool | None = None) -> None:
        """Serialize an APX node and write it to a UTF-8 file with LF line endings.

        Args:
            node: Builder :class:`~apx.base.Node` or parsed :class:`~apx.model.Node`.
            file_path: Destination filesystem path.
            version: Optional APX version override (for example ``"APX/1.3"``
                or ``"APX/1.2"``).
            compact: Optional override for compact numeric type references.

        Raises:
            TypeError: If ``node`` is not an :class:`~apx.base.Node` or
                :class:`~apx.model.Node`.
            ValueError: If ``version`` is invalid or node finalization fails.
            OSError: If the file cannot be opened or written.
        """
        self._set_version(version)
        if compact is not None:
            self.compact = compact
        model_node = self._prepare_node(node)
        self.node = model_node
        self._open(file_path)
        try:
            self._write_apx_node(model_node)
            assert self.fh is not None
            self.fh.write('\n')
        finally:
            self._close()

    def write_header_str(self, node: apx_model.Node | apx_base.Node, version: str | None = None) -> str:
        """Serialize only the ``APX/<ver>`` and ``N"<name>"`` header lines.

        Args:
            node: Builder :class:`~apx.base.Node` or parsed :class:`~apx.model.Node`.
            version: Optional APX version override.

        Returns:
            Two-line header string containing the APX version and node name.
        """
        self._set_version(version)
        model_node = self._prepare_node(node)
        self.node = model_node
        self._str_open()
        self._write_header(model_node)
        assert isinstance(self.fh, StringIO)
        return self.fh.getvalue()

    def write_body_str(self, node: apx_model.Node | apx_base.Node, version: str | None = None,
                       compact: bool | None = None) -> str:
        """Serialize only the type and port declarations, omitting header lines.

        Args:
            node: Builder :class:`~apx.base.Node` or parsed :class:`~apx.model.Node`.
            version: Optional APX version override.
            compact: Optional override for compact numeric type references.

        Returns:
            Serialized data-type, provide-port, and require-port lines.
        """
        self._set_version(version)
        if compact is not None:
            self.compact = compact
        model_node = self._prepare_node(node)
        self.node = model_node
        self._str_open()
        self._write_body(model_node)
        assert isinstance(self.fh, StringIO)
        return self.fh.getvalue()

    def _write_apx_node(self, node: apx_model.Node) -> None:
        self._write_header(node)
        self._write_body(node)

    def _write_header(self, node: apx_model.Node) -> None:
        self._add_line(f"APX/{self.major_version}.{self.minor_version}")
        self._add_line(f'N"{node.name}"')

    def _write_body(self, node: apx_model.Node) -> None:
        for data_type in node.data_types:
            self._write_data_type(data_type)
        for port in node.provide_ports:
            self._write_provide_port(port)
        for port in node.require_ports:
            self._write_require_port(port)

    def format_data_type(
        self,
        data_type: apx_model.DataType,
        node: apx_model.Node | None = None,
    ) -> str:
        """Format a single data type declaration line (``T"..."``).

        Args:
            data_type: Data type to format.
            node: Optional owning node used to resolve index-based type
                references.

        Returns:
            Serialized ``T"..."`` declaration line without a trailing newline.
        """
        if node is not None:
            self.node = node
        sig_str = self._write_data_signature(data_type.dsg)
        line = f'T"{data_type.name}"{sig_str}'
        if data_type.has_attributes and data_type.attributes is not None:
            attr_str = self._write_type_attributes(data_type.attributes)
            if attr_str:
                line += f':{attr_str}'
        return line

    def format_port(
        self,
        port: apx_model.Port,
        node: apx_model.Node | None = None,
        *,
        mirror: bool = False,
    ) -> str:
        """Format a single provide or require port declaration line.

        Args:
            port: Provide or require port to format.
            node: Optional owning node used to resolve index-based type
                references.
            mirror: If ``True``, invert the port direction (``P`` <-> ``R``).

        Returns:
            Serialized ``P"..."`` or ``R"..."`` declaration line without a
            trailing newline.
        """
        if node is not None:
            self.node = node
        is_provide = port.port_type == apx_base.PortType.PROVIDE
        if mirror:
            is_provide = not is_provide
        prefix = 'P' if is_provide else 'R'
        sig_str = self._write_data_signature(port.dsg)
        line = f'{prefix}"{port.name}"{sig_str}'
        if port.has_attributes and port.attributes is not None:
            attr_str = self._write_port_attributes(port.attributes)
            if attr_str:
                line += f':{attr_str}'
        return line

    def _write_data_type(self, data_type: apx_model.DataType) -> None:
        self._add_line(self.format_data_type(data_type))

    def _write_provide_port(self, port: apx_model.ProvidePort) -> None:
        self._add_line(self.format_port(port))

    def _write_require_port(self, port: apx_model.RequirePort) -> None:
        self._add_line(self.format_port(port))

    def _write_data_signature(self, dsg: apx_model.DataSignature) -> str:
        if dsg.element is None:
            return ""
        return self._write_data_element(dsg.element)

    def _write_data_element(self, elem: apx_model.DataElement) -> str:
        res = ""
        if elem.type_code == apx_base.TypeCode.RECORD:
            assert elem.elements is not None
            parts = [f'"{child.name}"{self._write_data_element(child)}' for child in elem.elements]
            res = "{" + "".join(parts) + "}"
        elif elem.type_code in (apx_base.TypeCode.TYPE_REF_PTR,
                                apx_base.TypeCode.TYPE_REF_NAME,
                                apx_base.TypeCode.TYPE_REF_ID):
            res = self._format_type_reference(elem)
        else:
            type_char = TYPE_CODE_TO_CHAR.get(elem.type_code)
            if type_char is None:
                raise ValueError(f"Unknown or unsupported type code: {elem.type_code}")
            res = type_char

        if elem.has_limits:
            res += f"({elem.lower_limit},{elem.upper_limit})"

        if elem.is_dynamic_array:
            res += f"[{elem.array_len}*]"
        elif elem.is_array:
            res += f"[{elem.array_len}]"

        return res

    def _format_type_reference(self, elem: apx_model.DataElement) -> str:
        use_index = self.minor_version == 2 or self.compact
        if elem.type_code == apx_base.TypeCode.TYPE_REF_PTR:
            data_type = elem.typeref
            assert isinstance(data_type, apx_model.DataType)
            if use_index:
                index = self._get_data_type_index(data_type)
                return f"T[{index}]"
            else:
                return f'T["{data_type.name}"]'
        elif elem.type_code == apx_base.TypeCode.TYPE_REF_NAME:
            name = elem.typeref
            assert isinstance(name, str)
            if use_index:
                index = self._find_data_type_index_by_name(name)
                return f"T[{index}]"
            else:
                return f'T["{name}"]'
        elif elem.type_code == apx_base.TypeCode.TYPE_REF_ID:
            idx = elem.typeref
            assert isinstance(idx, int)
            if not use_index and self.node is not None and idx < len(self.node.data_types):
                return f'T["{self.node.data_types[idx].name}"]'
            else:
                return f"T[{idx}]"
        else:
            raise ValueError(f"Invalid type reference type code: {elem.type_code}")

    def _get_data_type_index(self, data_type: apx_model.DataType) -> int:
        if self.node is not None:
            try:
                return self.node.data_types.index(data_type)
            except ValueError:
                pass
        if data_type.type_id != apx_base.INVALID_ID:
            return data_type.type_id
        raise ValueError(f"DataType '{data_type.name}' not found in node data types")

    def _find_data_type_index_by_name(self, name: str) -> int:
        if self.node is not None:
            for idx, dt in enumerate(self.node.data_types):
                if dt.name == name:
                    return idx
        raise ValueError(f"DataType with name '{name}' not found in node data types")

    def _write_port_attributes(self, attr: apx_model.PortAttributes) -> str:
        parts: list[str] = []
        if attr.has_init_value:
            parts.append(self._format_init_value(attr.init_value))
        if attr.is_parameter:
            parts.append("P")
        if attr.is_queued:
            parts.append(f"Q[{attr.queue_length}]")
        return ", ".join(parts)

    def _format_init_value(self, value: Any) -> str:
        return "=" + self._format_init_value_element(value)

    def _format_init_value_element(self, value: Any) -> str:
        if isinstance(value, bool):
            if self.minor_version == 2:
                return "1" if value else "0"
            return "true" if value else "false"
        elif isinstance(value, int):
            return str(value)
        elif isinstance(value, str):
            return f'"{value}"'
        elif isinstance(value, list):
            items = [self._format_init_value_element(elem) for elem in value]
            return "{" + ", ".join(items) + "}"
        elif isinstance(value, dict):
            items = [self._format_init_value_element(elem) for elem in value.values()]
            return "{" + ", ".join(items) + "}"
        else:
            raise ValueError(f"Unsupported init value type: {type(value)}")

    def _write_type_attributes(self, attr: apx_model.TypeAttributes) -> str:
        parts: list[str] = []
        for comp in attr.computations:
            if isinstance(comp, apx_model.ValueTable):
                parts.append(self._format_value_table(comp))
            elif isinstance(comp, apx_model.RationalScaling):
                parts.append(self._format_rational_scaling(comp))
            else:
                raise NotImplementedError(f"Unsupported computation type: {type(comp).__name__}")
        return ", ".join(parts)

    def _format_value_table(self, comp: apx_model.ValueTable) -> str:
        if comp.lower_limit is None or comp.lower_limit == 0:
            vt_items = ", ".join(f'"{v}"' for v in comp.values)
            return f"VT({vt_items})"
        elif len(comp.values) > 1 and comp.upper_limit == comp.lower_limit + len(comp.values) - 1:
            vt_items = ", ".join(f'"{v}"' for v in comp.values)
            return f"VT({comp.lower_limit}, {vt_items})"
        elif len(comp.values) == 1 and comp.lower_limit == comp.upper_limit:
            return f'VT({comp.lower_limit}, "{comp.values[0]}")'
        elif comp.lower_limit is not None and comp.upper_limit is not None:
            vt_items = ", ".join(f'"{v}"' for v in comp.values)
            return f"VT({comp.lower_limit}, {comp.upper_limit}, {vt_items})"
        else:
            vt_items = ", ".join(f'"{v}"' for v in comp.values)
            return f"VT({vt_items})"

    def _format_rational_scaling(self, comp: apx_model.RationalScaling) -> str:
        unit_str = f'"{comp.unit}"' if comp.unit is not None else '""'
        offset_val = int(comp.offset) if comp.offset.is_integer() else comp.offset
        return (
            f"RS({comp.lower_limit}, {comp.upper_limit}, {offset_val}, "
            f"{comp.numerator}, {comp.denominator}, {unit_str})"
        )


def upgrade_v12_text(apx_text: str, *, compact: bool = False) -> tuple[str, UpgradeReport]:
    """Upgrade an APX/1.2 (or APX/1.3) definition string to canonical APX/1.3 text.

    Automatically updates the header to ``APX/1.3``, expands type references to
    named ``T["..."]`` form (unless ``compact=True``), and rewrites ``a``
    (ASCII char) to ``A`` (UTF-8 char8) where non-ASCII UTF-8 initializers fit
    within the declared length.

    Args:
        apx_text: Source APX IDL text.
        compact: If ``True``, emit numeric ``T[index]`` type references in the
            upgraded output. Defaults to ``False``.

    Returns:
        A tuple ``(upgraded_text, report)`` containing the canonical APX/1.3
        text (with a trailing newline) and the corresponding
        :class:`~apx.parser.upgrade.UpgradeReport`.

    Raises:
        apx.exception.VersionError: If the source document contains blocking
            APX/1.2 incompatibilities (such as legacy ``u``/``U`` 64-bit
            integers or UTF-8 initializers that overflow their array length).
        apx.exception.ParseError: If ``apx_text`` has syntax errors.
    """
    parser = NodeParser()
    node = parser.loads(apx_text, auto_upgrade=True)
    report = parser.upgrade_report
    if report is None:
        report = UpgradeReport(source_version=(1, 3), is_v12=False, can_auto_upgrade=True)
    if not report.can_auto_upgrade:
        raise VersionError(report.format_message())
    upgraded = Writer(version="APX/1.3", compact=compact).write_str(node)
    if not upgraded.endswith("\n"):
        upgraded += "\n"
    return upgraded, report


def upgrade_v12_file(
    input_path: str | Path,
    output_path: str | Path | None = None,
    *,
    compact: bool = False,
) -> UpgradeReport:
    """Upgrade an APX/1.2 ``.apx`` file on disk to canonical APX/1.3.

    Reads ``input_path``, upgrades its contents with :func:`upgrade_v12_text`,
    and writes the resulting APX/1.3 file to ``output_path`` (or overwrites
    ``input_path`` in place if ``output_path`` is omitted).

    Args:
        input_path: Path to the source ``.apx`` file.
        output_path: Optional destination file path. When ``None``, upgrades
            ``input_path`` in place.
        compact: If ``True``, emit numeric ``T[index]`` type references.
            Defaults to ``False``.

    Returns:
        The :class:`~apx.parser.upgrade.UpgradeReport` describing what was inspected and
        upgraded.

    Raises:
        apx.exception.VersionError: If the file contains blocking APX/1.2
            incompatibilities that require manual edits.
        apx.exception.ParseError: If the file has syntax errors.
        OSError: If reading or writing the file fails.
    """
    src = Path(input_path)
    dst = Path(output_path) if output_path is not None else src
    text = src.read_text(encoding="utf-8")
    upgraded, report = upgrade_v12_text(text, compact=compact)
    dst.write_text(upgraded, encoding="utf-8", newline="\n")
    return report
