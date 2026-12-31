"""
Node parser for APX definition files
"""
from dataclasses import dataclass
from enum import Enum
import re
import sys
from typing import Literal, TextIO
import apx.base as apx_base
import apx.model as apx_model
from apx.exception import ParseError, VersionError
from apx.parser.base import strip_comment, split_type_declaration, split_port_declaration
from apx.parser.signature import SignatureParser
from apx.parser.attribute import AttributeParser
from apx.parser.upgrade import UpgradeReport, upgrade_v12_node


TypeRefStyle = Literal["none", "name", "index", "mixed"]


def _detect_type_reference_style(node: apx_model.Node) -> TypeRefStyle:
    """Inspect an unfinalized model node to classify its type reference syntax."""
    has_name = False
    has_index = False

    def _visit(elem: apx_model.DataElement | None) -> None:
        nonlocal has_name, has_index
        if elem is None:
            return
        if elem.type_code == apx_base.TypeCode.TYPE_REF_NAME:
            has_name = True
        elif elem.type_code == apx_base.TypeCode.TYPE_REF_ID:
            has_index = True
        elif elem.type_code == apx_base.TypeCode.RECORD and elem.elements is not None:
            for child in elem.elements:
                _visit(child)

    for dt in node.data_types:
        _visit(dt.data_element)
    for port in node.provide_ports:
        _visit(port.data_element)
    for port in node.require_ports:
        _visit(port.data_element)

    if has_name and has_index:
        return "mixed"
    if has_name:
        return "name"
    if has_index:
        return "index"
    return "none"


class FileSection(Enum):
    """
    Parser section in APX file
    """
    VERSION = 0
    NODE = 1
    TYPE = 2
    PORT = 3


@dataclass
class NodeParseState:
    """
    Internal parse state for NodeParser.
    """
    line_number: int = 0
    major_version: int = 0
    minor_version: int = 0
    accept_next: FileSection = FileSection.VERSION
    node: apx_model.Node | None = None
    data_element: apx_model.DataElement | None = None
    type_attributes: apx_model.TypeAttributes | None = None
    port_attributes: apx_model.PortAttributes | None = None


class NodeParser:
    """Parser for APX IDL node definitions (text documents or builder nodes).

    Parses APX/1.3 text via :meth:`loads` or converts a programmatic
    :class:`~apx.base.Node` via :meth:`from_base_node`, returning a finalized
    :class:`~apx.model.Node` ready for code generation, serialization, or
    runtime execution.

    Example:
        .. code-block:: python

            from apx.parser import NodeParser

            apx_text = '''APX/1.3
            N"Dashboard"
            R"VehicleSpeed"S:=0
            '''
            node = NodeParser().loads(apx_text)
    """

    def __init__(self) -> None:
        self.state: NodeParseState | None = None
        self.version_statement_re = re.compile(r'APX/(\d+)\.(\d+)')
        self.node_statement_re = re.compile(r'N"(\w+)"')
        self.signature_parser = SignatureParser()
        self.attribute_parser = AttributeParser()
        self.result: apx_base.Result | None = None
        self.upgrade_report: UpgradeReport | None = None
        self.type_reference_style: TypeRefStyle = "none"

    def _parse_text_unfinalized(self, apx_text: str) -> apx_model.Node:
        """Parse APX text into an unfinalized model Node and populate ``self.state``."""
        self.state = NodeParseState()
        self.upgrade_report = None
        self.type_reference_style = "none"
        result = apx_base.Result.NO_ERROR
        for line in apx_text.splitlines():
            self.state.line_number += 1
            processed_line = strip_comment(line).strip()
            if not processed_line:
                continue
            result = self._parse_line(processed_line)
            if result != apx_base.Result.NO_ERROR:
                self.result = result
                raise ParseError(
                    f"Error parsing line: {result.name}",
                    line_number=self.state.line_number
                )
        if self.state.node is None:
            self.result = apx_base.Result.PARSE_ERROR
            raise ParseError("No APX node found in text", line_number=self.state.line_number)
        self.type_reference_style = _detect_type_reference_style(self.state.node)
        return self.state.node

    def _prepare_type_elements(self, node: apx_model.Node) -> None:
        """Resolve type references and effective elements before init-value derivation."""
        assert self.state is not None
        all_ports = node.provide_ports + node.require_ports
        for port in all_ports:
            rc = port.follow_type_references(node.data_types, node.data_type_map)
            if rc != apx_base.Result.NO_ERROR:
                self.result = rc
                raise ParseError(
                    f"Error finalizing node '{node.name}': {rc.name}",
                    line_number=port.line_number or self.state.line_number,
                )
        for port in all_ports:
            rc = port.create_effective_element()
            if rc != apx_base.Result.NO_ERROR:
                self.result = rc
                raise ParseError(
                    f"Error finalizing node '{node.name}': {rc.name}",
                    line_number=port.line_number or self.state.line_number,
                )

    def inspect_version(self, apx_text: str) -> UpgradeReport:
        """Inspect an APX definition string for APX/1.2 to APX/1.3 compatibility.

        Parses the document without raising :class:`apx.exception.VersionError`
        for APX/1.2 input and reports any issues that would affect upgrading to
        APX/1.3.

        Args:
            apx_text: APX IDL definition text.

        Returns:
            An :class:`~apx.parser.upgrade.UpgradeReport` describing the detected
            version, compatibility findings, and whether automatic upgrade is
            possible.

        Raises:
            apx.exception.ParseError: If ``apx_text`` has syntax errors.
        """
        node = self._parse_text_unfinalized(apx_text)
        assert self.state is not None
        version = (self.state.major_version, self.state.minor_version)
        if version == (1, 2):
            self._prepare_type_elements(node)
            report = upgrade_v12_node(node, apply_changes=False)
        else:
            report = UpgradeReport(source_version=version, is_v12=False, can_auto_upgrade=True)
        self.upgrade_report = report
        return report

    def loads(
        self,
        apx_text: str,
        *,
        auto_upgrade: bool = False,
        warn_stream: TextIO | None = None,
        sort: bool = False,
    ) -> apx_model.Node:
        """Parse an APX IDL document from a string into a finalized node.

        When an ``APX/1.2`` document is encountered:

        - With ``auto_upgrade=False`` (default), writes a migration
          recommendation to ``warn_stream`` (defaulting to ``sys.stderr``) and
          raises :class:`apx.exception.VersionError`.
        - With ``auto_upgrade=True``, upgrades compatible ``APX/1.2`` nodes to
          ``APX/1.3`` (including rewriting ``a`` to ``A`` for non-ASCII UTF-8
          initializers that fit within their declared length) and records the
          details in ``self.upgrade_report``.

        Args:
            apx_text: APX IDL text document.
            auto_upgrade: Automatically upgrade compatible ``APX/1.2`` input to
                ``APX/1.3``. Defaults to ``False``.
            warn_stream: Optional text stream where the APX/1.2 migration
                notice is written when ``auto_upgrade=False``. Defaults to
                ``sys.stderr``.
            sort: Whether to sort data types, require ports, and provide ports
                alphabetically by name during finalization. Defaults to ``False``.

        Returns:
            A finalized :class:`apx.model.Node`.

        Raises:
            apx.exception.VersionError: If an ``APX/1.2`` document is parsed
                with ``auto_upgrade=False``, or if it contains blocking v1.2
                incompatibilities (such as legacy ``u``/``U`` 64-bit integers).
            apx.exception.ParseError: If ``apx_text`` contains syntax or
                semantic finalization errors.
        """
        node = self._parse_text_unfinalized(apx_text)
        assert self.state is not None
        if self.state.major_version == 1 and self.state.minor_version == 2:
            self._prepare_type_elements(node)
            report = upgrade_v12_node(node, apply_changes=auto_upgrade)
            self.upgrade_report = report
            if not auto_upgrade:
                stream = warn_stream if warn_stream is not None else sys.stderr
                stream.write(report.format_message() + "\n")
                self.result = apx_base.Result.VERSION_ERROR
                raise VersionError(report.format_message())
            if not report.can_auto_upgrade:
                self.result = apx_base.Result.VERSION_ERROR
                raise VersionError(report.format_message())
            self.state.minor_version = 3

        self.result = node.finalize(sort=sort)
        if self.result != apx_base.Result.NO_ERROR:
            err_line = node.last_error_line or self.state.line_number
            raise ParseError(
                f"Error finalizing node '{node.name}': {self.result.name}",
                line_number=err_line
            )
        return node

    def from_base_node(self, base_node: apx_base.Node, *, sort: bool = False) -> apx_model.Node:
        """Convert and finalize a builder :class:`~apx.base.Node` into a model node.

        Args:
            base_node: High-level :class:`~apx.base.Node` constructed with
                :class:`~apx.base.DataType`, :class:`~apx.base.RequirePort`, and
                :class:`~apx.base.ProvidePort`.
            sort: Whether to sort data types, require ports, and provide ports
                alphabetically by name during finalization. Defaults to ``False``.

        Returns:
            A finalized :class:`~apx.model.Node`.

        Raises:
            TypeError: If ``base_node`` is not an :class:`~apx.base.Node`.
            apx.exception.ParseError: If any type signature, port signature, or
                attribute string cannot be parsed or finalized.
        """
        if not isinstance(base_node, apx_base.Node):
            raise TypeError(f"Expected apx.base.Node, got {type(base_node).__name__}")
        self.state = NodeParseState()
        self.state.node = apx_model.Node(base_node.name)

        # 1. Add Data Types
        for base_type in base_node.data_types:
            result = self._accept_type_declaration_parts(
                base_type.name,
                base_type.dsg,
                base_type.attributes
            )
            if result != apx_base.Result.NO_ERROR:
                self.result = result
                raise ParseError(
                    f"Error parsing data type '{base_type.name}' signature '{base_type.dsg}': {result.name}"
                )

        # 2. Add Require Ports
        for base_port in base_node.require_ports:
            result = self._accept_port_declaration_parts(
                'R',
                base_port.name,
                base_port.dsg,
                base_port.attributes
            )
            if result != apx_base.Result.NO_ERROR:
                self.result = result
                raise ParseError(
                    f"Error parsing require port '{base_port.name}' signature '{base_port.dsg}': {result.name}"
                )

        # 3. Add Provide Ports
        for base_port in base_node.provide_ports:
            result = self._accept_port_declaration_parts(
                'P',
                base_port.name,
                base_port.dsg,
                base_port.attributes
            )
            if result != apx_base.Result.NO_ERROR:
                self.result = result
                raise ParseError(
                    f"Error parsing provide port '{base_port.name}' signature '{base_port.dsg}': {result.name}"
                )

        # 4. Finalize
        self.type_reference_style = _detect_type_reference_style(self.state.node)
        self.result = self.state.node.finalize(sort=sort)
        if self.result != apx_base.Result.NO_ERROR:
            raise ParseError(
                f"Error finalizing node '{base_node.name}': {self.result.name}"
            )
        return self.state.node

    def _finalize(self) -> None:
        self.result = apx_base.Result.NO_ERROR

    def _parse_line(self, line: str) -> apx_base.Result:
        assert self.state is not None
        if self.state.accept_next == FileSection.VERSION:
            result = self._accept_version_line(line)
        elif self.state.accept_next == FileSection.NODE:
            result = self._accept_node_declaration(line)
        elif self.state.accept_next == FileSection.TYPE:
            result = self._accept_type_or_port_declaration(line)
        else:
            result = self._accept_port_declaration(line)
        return result

    def _accept_version_line(self, line: str) -> apx_base.Result:
        assert self.state is not None
        match = self.version_statement_re.match(line)
        if match is not None:
            self.state.major_version = int(match.group(1))
            self.state.minor_version = int(match.group(2))
            return self._accecpt_apx_version(self.state.major_version, self.state.minor_version)
        return apx_base.Result.PARSE_ERROR

    def _accecpt_apx_version(self, major_version: int, minor_version: int) -> apx_base.Result:
        assert self.state is not None
        if major_version == 1 and 2 <= minor_version <= 3:
            self.state.accept_next = FileSection.NODE
            return apx_base.Result.NO_ERROR
        return apx_base.Result.VERSION_ERROR

    def _accept_node_declaration(self, line: str) -> apx_base.Result:
        assert self.state is not None
        match = self.node_statement_re.match(line)
        if match is not None:
            node_name = match.group(1)
            self.state.node = apx_model.Node(node_name, self.state.line_number)
            self.state.accept_next = FileSection.TYPE
            return apx_base.Result.NO_ERROR
        return apx_base.Result.PARSE_ERROR

    def _accept_type_or_port_declaration(self, line: str) -> apx_base.Result:
        assert self.state is not None
        parts1 = split_type_declaration(line)
        if isinstance(parts1, tuple):
            return self._accept_type_declaration_parts(*parts1)
        else:
            parts2 = split_port_declaration(line)
            if isinstance(parts2, tuple):
                self.state.accept_next = FileSection.PORT
                return self._accept_port_declaration_parts(*parts2)
        return apx_base.Result.PARSE_ERROR

    def _accept_port_declaration(self, line: str) -> apx_base.Result:
        parts = split_port_declaration(line)
        if isinstance(parts, tuple):
            return self._accept_port_declaration_parts(*parts)
        return apx_base.Result.PARSE_ERROR

    def _accept_type_declaration_parts(
        self,
        name: str,
        signature_string: str,
        attribute_string: str | None
    ) -> apx_base.Result:
        assert self.state is not None and self.state.node is not None
        result = self._parse_data_signature(signature_string)
        has_attributes = False
        if result == apx_base.Result.NO_ERROR and attribute_string is not None:
            has_attributes = True
            result = self._parse_type_attributes(attribute_string)
        if result == apx_base.Result.NO_ERROR:
            assert self.state.data_element is not None
            data_type = apx_model.DataType(name, self.state.line_number)
            data_type.data_element = self.state.data_element
            if has_attributes:
                data_type.attributes = self.state.type_attributes
            self.state.node.append(data_type)
        return result

    def _accept_port_declaration_parts(
        self,
        port_type_string: str,
        name: str,
        signature_string: str,
        attribute_string: str | None
    ) -> apx_base.Result:
        assert self.state is not None and self.state.node is not None
        result = self._parse_data_signature(signature_string)
        has_attributes = False
        if result == apx_base.Result.NO_ERROR and attribute_string is not None:
            has_attributes = True
            result = self._parse_port_attributes(attribute_string)
        if result == apx_base.Result.NO_ERROR:
            assert self.state.data_element is not None
            port: apx_model.RequirePort | apx_model.ProvidePort
            if port_type_string == 'R':
                port = apx_model.RequirePort(name, self.state.line_number)
            elif port_type_string == 'P':
                port = apx_model.ProvidePort(name, self.state.line_number)
            else:
                return apx_base.Result.PARSE_ERROR
            port.data_element = self.state.data_element
            if has_attributes:
                port.attributes = self.state.port_attributes
            self.state.node.append(port)
        return result

    def _parse_data_signature(self, signature: str) -> apx_base.Result:
        assert self.state is not None
        result = self.signature_parser.parse_signature(signature)
        if result == apx_base.Result.NO_ERROR:
            self.state.data_element = self.signature_parser.take_data_element()
        return result

    def _parse_type_attributes(self, attribute_string: str) -> apx_base.Result:
        assert self.state is not None
        result, attributes_object = self.attribute_parser.parse_type_attributes(attribute_string)
        if result == apx_base.Result.NO_ERROR:
            self.state.type_attributes = attributes_object
        return result

    def _parse_port_attributes(self, attribute_string: str) -> apx_base.Result:
        assert self.state is not None
        result, attributes_object = self.attribute_parser.parse_port_attributes(attribute_string)
        if result == apx_base.Result.NO_ERROR:
            self.state.port_attributes = attributes_object
        return result


def inspect_v12_text(apx_text: str) -> UpgradeReport:
    """Inspect an APX definition string for APX/1.2 to APX/1.3 upgrade compatibility.

    Convenience wrapper around :meth:`NodeParser.inspect_version`.

    Args:
        apx_text: APX IDL definition text.

    Returns:
        An :class:`~apx.parser.upgrade.UpgradeReport` summarizing compatibility findings
        and whether automatic upgrade is possible.

    Raises:
        apx.exception.ParseError: If ``apx_text`` has syntax errors.
    """
    return NodeParser().inspect_version(apx_text)
