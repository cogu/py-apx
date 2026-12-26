"""Application callback resolution and header generator (``ApxNode_<Name>_Cbk.h``)."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
import re
import cfile
import cfile.core
from apx.generator.config import (
    CallbackConfig,
    GeneratorConfig,
    make_capx_style,
    make_file_header,
    make_section_banner,
)
from apx.generator.type_generator import make_include_guard
from apx.generator.type_model import (
    DynamicArrayTypeInfo,
    FixedArrayTypeInfo,
    RecordTypeInfo,
    ResolvedPort,
    ResolvedStaticNode,
    ScalarTypeInfo,
    StringTypeInfo,
)

_C = cfile.CFactory()
_C_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _validate_c_ident(name: str, context: str) -> str:
    if not _C_IDENT_RE.match(name):
        raise ValueError(f"Invalid C identifier '{name}' for {context}")
    return name


@dataclass(frozen=True)
class ResolvedCallbacks:
    """Resolved callback bindings for a static APX node.

    Attributes:
        node_name: APX node name.
        require_port_callbacks: Mapping from require ``port_id`` to C data callback name.
            Require ports absent from this mapping are polled (``NULL`` in dispatch table).
        on_read_error_cbk: Read-error callback name, or ``None`` if omitted.
        provide_count_per_port: Mapping from provide ``port_id`` to per-port count callback name.
        provide_count_node_wide: Node-wide provide count callback name, or ``None``.
        require_count_per_port: Mapping from require ``port_id`` to per-port count callback name.
        require_count_node_wide: Node-wide require count callback name, or ``None``.
    """

    node_name: str
    require_port_callbacks: dict[int, str]
    on_read_error_cbk: str | None
    provide_count_per_port: dict[int, str]
    provide_count_node_wide: str | None
    require_count_per_port: dict[int, str]
    require_count_node_wide: str | None

    @property
    def has_require_dispatch(self) -> bool:
        """Return ``True`` if at least one require port has a data callback."""
        return bool(self.require_port_callbacks)

    @property
    def has_provide_count_handler(self) -> bool:
        """Return ``True`` if any provide-port connection-count callback is enabled."""
        return self.provide_count_node_wide is not None or bool(self.provide_count_per_port)

    @property
    def has_require_count_handler(self) -> bool:
        """Return ``True`` if any require-port connection-count callback is enabled."""
        return self.require_count_node_wide is not None or bool(self.require_count_per_port)

    @property
    def has_any_callback(self) -> bool:
        """Return ``True`` if any callback is configured (controls ``_Cbk.h`` emission)."""
        return (
            self.has_require_dispatch
            or self.has_provide_count_handler
            or self.has_require_count_handler
        )

    @property
    def cbk_header_name(self) -> str:
        """Return the callback header filename ``ApxNode_<Name>_Cbk.h``."""
        return f"ApxNode_{self.node_name}_Cbk.h"


def _resolve_port_callbacks(
    node_name: str,
    ports: tuple[ResolvedPort, ...],
    spec: bool | Sequence[str] | Mapping[str, str],
    *,
    direction_label: str,
    default_suffix: str,
) -> dict[int, str]:
    if spec is False:
        return {}
    if spec is True:
        return {port.port_id: f"{node_name}_{port.name}_{default_suffix}" for port in ports}
    ports_by_name = {port.name: port for port in ports}
    result: dict[int, str] = {}
    if isinstance(spec, Mapping):
        for port_name, cbk_name in spec.items():
            port = ports_by_name.get(port_name)
            if port is None:
                raise ValueError(f"Unknown {direction_label} port '{port_name}' on node '{node_name}'")
            result[port.port_id] = _validate_c_ident(cbk_name, f"{direction_label} port '{port_name}' callback")
        return result
    if isinstance(spec, Sequence) and not isinstance(spec, str):
        for port_name in spec:
            port = ports_by_name.get(port_name)
            if port is None:
                raise ValueError(f"Unknown {direction_label} port '{port_name}' on node '{node_name}'")
            result[port.port_id] = f"{node_name}_{port.name}_{default_suffix}"
        return result
    raise TypeError(f"Unsupported callback specification type for {direction_label} ports: {type(spec).__name__}")


def _resolve_count_callbacks(
    node_name: str,
    ports: tuple[ResolvedPort, ...],
    spec: bool | str | Sequence[str] | Mapping[str, str],
    *,
    direction_label: str,
) -> tuple[dict[int, str], str | None]:
    if spec is False:
        return {}, None
    if isinstance(spec, str):
        if not ports:
            return {}, None
        if spec == "*":
            cap_dir = "Provide" if direction_label == "provide" else "Require"
            return {}, f"{node_name}_{cap_dir}PortConnectionCount_Cbk"
        return {}, _validate_c_ident(spec, f"{direction_label} node-wide connection count callback")
    per_port = _resolve_port_callbacks(
        node_name,
        ports,
        spec,
        direction_label=direction_label,
        default_suffix="ConnectionCount_Cbk",
    )
    return per_port, None


def resolve_callbacks(
    resolved: ResolvedStaticNode,
    config: CallbackConfig | None,
) -> ResolvedCallbacks:
    """Resolve a :class:`~apx.generator.config.CallbackConfig` against a static node.

    Args:
        resolved: Resolved static node metadata.
        config: Optional :class:`~apx.generator.config.CallbackConfig`. When ``None``,
            returns an empty :class:`ResolvedCallbacks` (all ports polled).

    Returns:
        A validated :class:`ResolvedCallbacks` binding.

    Raises:
        ValueError: If a referenced port name does not exist in the specified direction
            or if a custom callback name is not a valid C identifier.
    """
    node_name = resolved.name
    if config is None:
        return ResolvedCallbacks(
            node_name=node_name,
            require_port_callbacks={},
            on_read_error_cbk=None,
            provide_count_per_port={},
            provide_count_node_wide=None,
            require_count_per_port={},
            require_count_node_wide=None,
        )

    req_cbks = _resolve_port_callbacks(
        node_name,
        resolved.require_ports,
        config.require_ports,
        direction_label="require",
        default_suffix="Cbk",
    )
    prov_cnt_map, prov_cnt_wide = _resolve_count_callbacks(
        node_name,
        resolved.provide_ports,
        config.provide_count,
        direction_label="provide",
    )
    req_cnt_map, req_cnt_wide = _resolve_count_callbacks(
        node_name,
        resolved.require_ports,
        config.require_count,
        direction_label="require",
    )

    on_read_error_cbk: str | None = None
    if req_cbks and config.on_read_error is not False:
        if config.on_read_error is True:
            on_read_error_cbk = f"{node_name}_OnReadError_Cbk"
        elif isinstance(config.on_read_error, str):
            on_read_error_cbk = _validate_c_ident(config.on_read_error, "on_read_error callback")
        else:
            raise TypeError(
                f"Unsupported on_read_error specification type: {type(config.on_read_error).__name__}"
            )

    return ResolvedCallbacks(
        node_name=node_name,
        require_port_callbacks=req_cbks,
        on_read_error_cbk=on_read_error_cbk,
        provide_count_per_port=prov_cnt_map,
        provide_count_node_wide=prov_cnt_wide,
        require_count_per_port=req_cnt_map,
        require_count_node_wide=req_cnt_wide,
    )


class CallbackHeaderGenerator:
    """Generates ``ApxNode_<Name>_Cbk.h`` containing application-implemented callback prototypes.

    Args:
        resolved: Resolved static node metadata.
        callbacks: Resolved callback bindings from :func:`resolve_callbacks`.
        config: Optional :class:`~apx.generator.config.GeneratorConfig`.
        types_header_name: Optional filename of the active ``*_Types.h`` header.
    """

    def __init__(
        self,
        resolved: ResolvedStaticNode,
        callbacks: ResolvedCallbacks,
        config: GeneratorConfig | None = None,
        *,
        types_header_name: str | None = None,
    ) -> None:
        self._resolved = resolved
        self._callbacks = callbacks
        self._config = config if config is not None else GeneratorConfig(style=make_capx_style())
        self._types_header_name = types_header_name
        self._writer = cfile.Writer(self._config.style)

    @property
    def filename(self) -> str:
        """Return the callback header filename ``ApxNode_<Name>_Cbk.h``."""
        return self._callbacks.cbk_header_name

    def build_sequence(self) -> cfile.core.Sequence:
        """Construct the complete ``cfile`` AST sequence for ``ApxNode_<Name>_Cbk.h``.

        Returns:
            A :class:`cfile.core.Sequence` ready to render to string or disk.
        """
        node_name = self._resolved.name
        guard = make_include_guard(self.filename)
        active_req_ports = [
            port for port in self._resolved.require_ports if port.port_id in self._callbacks.require_port_callbacks
        ]

        includes = _C.sequence()
        includes.extend(make_section_banner("INCLUDES"))
        needs_types_hdr, needs_stdbool, needs_stdint = self._analyze_callback_includes(active_req_ports)
        if needs_types_hdr and self._types_header_name is not None:
            includes.append(_C.include_directive(self._types_header_name))
        includes.append(_C.include_directive("apx/error.h"))
        includes.append(_C.include_directive("apx/types.h"))
        if needs_stdbool:
            includes.append(_C.include_directive("stdbool.h", sys=True))
        if needs_stdint:
            includes.append(_C.include_directive("stdint.h", sys=True))

        body = _C.sequence()
        body.extend(make_section_banner("PUBLIC FUNCTION PROTOTYPES"))

        if self._callbacks.has_require_dispatch:
            for port in self._resolved.require_ports:
                cbk_name = self._callbacks.require_port_callbacks.get(port.port_id)
                if cbk_name is not None:
                    body.append(_C.declaration_statement(self._make_data_callback_function(cbk_name, port)))
                else:
                    body.append(
                        _C.line_comment(
                            f"Port {port.port_id} ({port.name}) is polled via "
                            f"ApxNode_Read_{node_name}_{port.name}()"
                        )
                    )

        self._append_count_prototypes(body)

        if self._callbacks.on_read_error_cbk is not None:
            err_fn = _C.function(
                self._callbacks.on_read_error_cbk,
                "void",
                params=[
                    _C.variable("port_id", "apx_port_id_t"),
                    _C.variable("error", "apx_error_t"),
                ],
            )
            body.append(_C.declaration_statement(err_fn))

        doc = _C.sequence([
            make_file_header(
                self.filename,
                f"Application callback prototypes for static node {node_name}",
                include_version=self._config.include_version,
            ),
        ])
        doc.extend(_C.header_guard(guard, body, extern_c=True, includes=includes))
        return doc

    def _analyze_callback_includes(self, active_req_ports: list[ResolvedPort]) -> tuple[bool, bool, bool]:
        needs_types = False
        needs_stdbool = False
        needs_stdint = False
        for port in active_req_ports:
            vt = port.value_type
            if isinstance(vt, ScalarTypeInfo):
                if vt.c_type_name != vt.wire_spec.c_type:
                    needs_types = True
                elif vt.wire_spec.c_type == "bool":
                    needs_stdbool = True
                else:
                    needs_stdint = True
            elif isinstance(vt, FixedArrayTypeInfo):
                if isinstance(vt.elem_type, RecordTypeInfo):
                    needs_types = True
                elif vt.elem_type.c_type_name != vt.elem_type.wire_spec.c_type:
                    needs_types = True
                elif vt.elem_type.wire_spec.c_type == "bool":
                    needs_stdbool = True
                else:
                    needs_stdint = True
            elif isinstance(vt, DynamicArrayTypeInfo):
                if vt.pointer_style:
                    needs_stdint = True
                    if self._types_header_name is not None:
                        needs_types = True
                else:
                    needs_types = True
            elif isinstance(vt, RecordTypeInfo):
                needs_types = True
        return (needs_types and self._types_header_name is not None), needs_stdbool, needs_stdint

    def _make_data_callback_function(self, cbk_name: str, port: ResolvedPort) -> cfile.core.Function:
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
        return _C.function(cbk_name, "void", params=params)

    def _append_count_prototypes(self, body: cfile.core.Sequence) -> None:
        if self._callbacks.provide_count_node_wide is not None:
            body.append(
                _C.declaration_statement(
                    _C.function(
                        self._callbacks.provide_count_node_wide,
                        "void",
                        params=[
                            _C.variable("port_id", "apx_port_id_t"),
                            _C.variable("count", "apx_port_count_t"),
                        ],
                    )
                )
            )
        else:
            for port in self._resolved.provide_ports:
                cbk_name = self._callbacks.provide_count_per_port.get(port.port_id)
                if cbk_name is not None:
                    body.append(
                        _C.declaration_statement(
                            _C.function(cbk_name, "void", params=[_C.variable("count", "apx_port_count_t")])
                        )
                    )

        if self._callbacks.require_count_node_wide is not None:
            body.append(
                _C.declaration_statement(
                    _C.function(
                        self._callbacks.require_count_node_wide,
                        "void",
                        params=[
                            _C.variable("port_id", "apx_port_id_t"),
                            _C.variable("count", "apx_port_count_t"),
                        ],
                    )
                )
            )
        else:
            for port in self._resolved.require_ports:
                cbk_name = self._callbacks.require_count_per_port.get(port.port_id)
                if cbk_name is not None:
                    body.append(
                        _C.declaration_statement(
                            _C.function(cbk_name, "void", params=[_C.variable("count", "apx_port_count_t")])
                        )
                    )

    def write_str(self) -> str:
        """Render ``ApxNode_<Name>_Cbk.h`` as a formatted C header string (with trailing newline)."""
        return self._writer.write_str(self.build_sequence(), trim_end=False)

    def write_file(self, dest_dir: str | Path | None = None) -> Path:
        """Write ``ApxNode_<Name>_Cbk.h`` to ``dest_dir`` (or configured ``include_dir``).

        Args:
            dest_dir: Optional directory override.

        Returns:
            Path to the written callback header file.
        """
        target_dir = Path(dest_dir) if dest_dir is not None else self._config.resolve_include_dir()
        target_dir.mkdir(parents=True, exist_ok=True)
        out_path = target_dir / self.filename
        self._writer.write_file(self.build_sequence(), str(out_path))
        return out_path
