"""Static C APX node header and source generator (``ApxNode_<Name>.h`` and ``.c``)."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
import cfile
import cfile.core
from apx.generator.callback_generator import (
    CallbackHeaderGenerator,
    ResolvedCallbacks,
    resolve_callbacks,
)
from apx.generator.config import (
    GeneratedFiles,
    GeneratorConfig,
    make_capx_style,
    make_file_header,
    make_section_banner,
)
from apx.generator.type_generator import TypeHeaderGenerator, make_include_guard
from apx.generator.type_model import (
    LimitMacros,
    NodeInput,
    ResolvedScalarPort,
    ResolvedStaticNode,
    build_shared_types_model,
    build_static_node_model,
)

_C = cfile.CFactory()
_CLIENT_STRUCT = _C.struct("apx_client_tag")
_NODE_INST_STRUCT = _C.struct("apx_node_instance_tag")


def _port_id_macro(node_name: str, port: ResolvedScalarPort) -> str:
    direction = "PROVIDE" if port.is_provide else "REQUIRE"
    return f"APX_{node_name.upper()}_{direction}_PORT_{port.name.upper()}"


def _offset_macro(port: ResolvedScalarPort) -> str:
    prefix = "TX" if port.is_provide else "RX"
    return f"APX_{prefix}_OFFSET_{port.name.upper()}"


def _length_macro(port: ResolvedScalarPort) -> str:
    prefix = "TX" if port.is_provide else "RX"
    return f"APX_{prefix}_LEN_{port.name.upper()}"


def _build_range_condition(var_name: str, limits: LimitMacros) -> str:
    checks: list[str] = []
    if limits.check_lower:
        checks.append(f"({var_name} < {limits.lower_macro})")
    if limits.check_upper:
        checks.append(f"({var_name} > {limits.upper_macro})")
    if len(checks) == 1:
        return checks[0].strip("()")
    return " || ".join(checks)


def _zero_init_literal(port: ResolvedScalarPort) -> str:
    if port.wire_spec.c_type == "bool":
        return "false"
    if not port.wire_spec.is_signed:
        return "0ULL" if port.wire_spec.wire_size == 8 else "0u"
    return "0LL" if port.wire_spec.wire_size == 8 else "0"


def _format_init_comment(port: ResolvedScalarPort) -> str:
    init_val = port.port_instance.model_port.proper_init_value
    if init_val is None:
        return port.name
    if port.wire_spec.c_type == "bool":
        bool_str = "true" if init_val else "false"
        return f"{port.name} := {bool_str}"
    return f"{port.name} := {init_val}"


class NodeGenerator:
    """Generates static C APX node files targeting ``apx/static_node.h`` in ``c-apx``.

    Emits ``ApxNode_<Name>.h``, ``ApxNode_<Name>.c``, and (when explicit data types
    or range-limit constants exist, or ``create_port_types=True``) ``<Name>_Types.h``
    using ``autosar.model`` and ``cfile``.

    Args:
        config: Optional :class:`~apx.generator.config.GeneratorConfig`.

    Example:
        .. code-block:: python

            import apx
            from apx.generator import GeneratorConfig, NodeGenerator

            node = apx.Node("TempSensor")
            node.append(apx.ProvidePort("AmbientTemp", "c(-40,125)", "=20"))

            gen = NodeGenerator(GeneratorConfig(output_dir="out"))
            files = gen.generate(node)
    """

    def __init__(self, config: GeneratorConfig | None = None) -> None:
        self._config = config if config is not None else GeneratorConfig(style=make_capx_style())
        self._writer = cfile.Writer(self._config.style)

    @property
    def config(self) -> GeneratorConfig:
        """Return the active :class:`~apx.generator.config.GeneratorConfig`."""
        return self._config

    def resolve(self, node: NodeInput) -> ResolvedStaticNode:
        """Validate and resolve ``node`` into a :class:`~apx.generator.type_model.ResolvedStaticNode`.

        Args:
            node: APX/1.3 IDL string, builder :class:`~apx.base.Node`, parsed
                :class:`~apx.model.Node`, or :class:`~apx.runtime.node_instance.NodeInstance`.

        Returns:
            Resolved static node representation.
        """
        return build_static_node_model(
            node,
            create_port_types=self._config.create_port_types,
            dynamic_byte_array_style=self._config.dynamic_byte_array_style,
        )

    def render_strings(self, node: NodeInput) -> dict[str, str]:
        """Render all generated C files for ``node`` in memory as a ``filename -> source`` mapping.

        Args:
            node: APX node definition (text, builder node, model node, or runtime instance).

        Returns:
            Dictionary mapping ``ApxNode_<Name>.h``, ``ApxNode_<Name>.c``, and
            (when applicable) ``<Name>_Types.h`` to their formatted C source strings.
        """
        resolved = self.resolve(node)
        callbacks = resolve_callbacks(resolved, self._config.callbacks)
        header_name = f"ApxNode_{resolved.name}.h"
        source_name = f"ApxNode_{resolved.name}.c"
        rendered: dict[str, str] = {}
        types_header_name: str | None = None
        if resolved.has_types_header:
            type_gen = TypeHeaderGenerator(resolved, config=self._config)
            types_header_name = type_gen.filename
            rendered[types_header_name] = type_gen.write_str()
        if callbacks.has_any_callback:
            cbk_gen = CallbackHeaderGenerator(
                resolved, callbacks, config=self._config, types_header_name=types_header_name
            )
            rendered[cbk_gen.filename] = cbk_gen.write_str()
        rendered[header_name] = self._writer.write_str(
            self._build_node_header(resolved, types_header_name, header_name),
            trim_end=False,
        )
        rendered[source_name] = self._writer.write_str(
            self._build_node_source(resolved, header_name, source_name, callbacks),
            trim_end=False,
        )
        return rendered

    def render_nodes(self, nodes: Sequence[NodeInput]) -> dict[str, str]:
        """Render C files for multiple nodes, sharing ``types_header_name`` when configured.

        When ``config.types_header_name`` is set, all nodes share a single merged
        and deduplicated types header. Otherwise each node renders its own
        ``<Name>_Types.h`` (when non-empty).

        Args:
            nodes: Sequence of APX node definitions.

        Returns:
            Dictionary mapping each generated filename to its formatted C source string.

        Raises:
            ValueError: If two nodes share the same node name or define conflicting shared types.
        """
        resolved_nodes = self._resolve_unique_nodes(nodes)
        rendered: dict[str, str] = {}
        shared_types_name: str | None = None

        if self._config.types_header_name is not None:
            merged = build_shared_types_model(
                resolved_nodes,
                create_port_types=self._config.create_port_types,
                dynamic_byte_array_style=self._config.dynamic_byte_array_style,
            )
            if merged.has_content:
                type_gen = TypeHeaderGenerator(merged, config=self._config)
                shared_types_name = type_gen.filename
                rendered[shared_types_name] = type_gen.write_str()

        for resolved in resolved_nodes:
            callbacks = resolve_callbacks(resolved, self._config.callbacks)
            types_name = shared_types_name
            if self._config.types_header_name is None and resolved.has_types_header:
                type_gen = TypeHeaderGenerator(resolved, config=self._config)
                types_name = type_gen.filename
                rendered[types_name] = type_gen.write_str()
            if callbacks.has_any_callback:
                cbk_gen = CallbackHeaderGenerator(
                    resolved, callbacks, config=self._config, types_header_name=types_name
                )
                rendered[cbk_gen.filename] = cbk_gen.write_str()
            header_name = f"ApxNode_{resolved.name}.h"
            source_name = f"ApxNode_{resolved.name}.c"
            rendered[header_name] = self._writer.write_str(
                self._build_node_header(resolved, types_name, header_name),
                trim_end=False,
            )
            rendered[source_name] = self._writer.write_str(
                self._build_node_source(resolved, header_name, source_name, callbacks),
                trim_end=False,
            )
        return rendered

    def generate(
        self,
        node: NodeInput,
        output_dir: str | Path | None = None,
    ) -> GeneratedFiles:
        """Generate and write ``ApxNode_<Name>.h``, ``ApxNode_<Name>.c``, and optional ``<Name>_Types.h`` to disk.

        Args:
            node: APX node definition (text, builder node, model node, or runtime instance).
            output_dir: Optional output directory override (overrides both
                ``include_dir`` and ``src_dir`` when supplied).

        Returns:
            A :class:`~apx.generator.config.GeneratedFiles` record containing the written paths.
        """
        resolved = self.resolve(node)
        inc_dir, src_dir = self._prepare_output_dirs(output_dir)

        types_path: Path | None = None
        types_header_name: str | None = None
        if resolved.has_types_header:
            type_gen = TypeHeaderGenerator(resolved, config=self._config)
            types_path = type_gen.write_file(dest_dir=inc_dir)
            types_header_name = type_gen.filename

        return self._write_node_files(resolved, inc_dir, src_dir, types_header_name, types_path)

    def generate_nodes(
        self,
        nodes: Sequence[NodeInput],
        output_dir: str | Path | None = None,
    ) -> list[GeneratedFiles]:
        """Generate and write files for multiple nodes, sharing ``types_header_name`` when configured.

        Args:
            nodes: Sequence of APX node definitions.
            output_dir: Optional output directory override (overrides both
                ``include_dir`` and ``src_dir`` when supplied).

        Returns:
            List of :class:`~apx.generator.config.GeneratedFiles` records in the same order as ``nodes``.

        Raises:
            ValueError: If two nodes share the same node name or define conflicting shared types.
        """
        resolved_nodes = self._resolve_unique_nodes(nodes)
        inc_dir, src_dir = self._prepare_output_dirs(output_dir)

        shared_types_path: Path | None = None
        shared_types_name: str | None = None
        if self._config.types_header_name is not None:
            merged = build_shared_types_model(
                resolved_nodes,
                create_port_types=self._config.create_port_types,
                dynamic_byte_array_style=self._config.dynamic_byte_array_style,
            )
            if merged.has_content:
                type_gen = TypeHeaderGenerator(merged, config=self._config)
                shared_types_path = type_gen.write_file(dest_dir=inc_dir)
                shared_types_name = type_gen.filename

        results: list[GeneratedFiles] = []
        for resolved in resolved_nodes:
            types_path = shared_types_path
            types_name = shared_types_name
            if self._config.types_header_name is None and resolved.has_types_header:
                type_gen = TypeHeaderGenerator(resolved, config=self._config)
                types_path = type_gen.write_file(dest_dir=inc_dir)
                types_name = type_gen.filename
            results.append(self._write_node_files(resolved, inc_dir, src_dir, types_name, types_path))
        return results

    def _resolve_unique_nodes(self, nodes: Sequence[NodeInput]) -> list[ResolvedStaticNode]:
        resolved_nodes: list[ResolvedStaticNode] = []
        seen_names: set[str] = set()
        for node in nodes:
            resolved = self.resolve(node)
            if resolved.name in seen_names:
                raise ValueError(f"Duplicate node name '{resolved.name}' in multi-node generation")
            seen_names.add(resolved.name)
            resolved_nodes.append(resolved)
        return resolved_nodes

    def _prepare_output_dirs(self, output_dir: str | Path | None) -> tuple[Path, Path]:
        inc_dir = Path(output_dir) if output_dir is not None else self._config.resolve_include_dir()
        src_dir = Path(output_dir) if output_dir is not None else self._config.resolve_src_dir()
        inc_dir.mkdir(parents=True, exist_ok=True)
        src_dir.mkdir(parents=True, exist_ok=True)
        return inc_dir, src_dir

    def _write_node_files(
        self,
        resolved: ResolvedStaticNode,
        inc_dir: Path,
        src_dir: Path,
        types_header_name: str | None,
        types_path: Path | None,
    ) -> GeneratedFiles:
        callbacks = resolve_callbacks(resolved, self._config.callbacks)
        cbk_path: Path | None = None
        if callbacks.has_any_callback:
            cbk_gen = CallbackHeaderGenerator(
                resolved, callbacks, config=self._config, types_header_name=types_header_name
            )
            cbk_path = cbk_gen.write_file(dest_dir=inc_dir)

        header_name = f"ApxNode_{resolved.name}.h"
        header_path = inc_dir / header_name
        self._writer.write_file(
            self._build_node_header(resolved, types_header_name, header_name),
            str(header_path),
        )

        source_name = f"ApxNode_{resolved.name}.c"
        source_path = src_dir / source_name
        self._writer.write_file(
            self._build_node_source(resolved, header_name, source_name, callbacks),
            str(source_path),
        )

        return GeneratedFiles(
            types_header=types_path,
            node_header=header_path,
            node_source=source_path,
            callback_header=cbk_path,
        )

    def _make_lifecycle_functions(
        self,
        node_name: str,
    ) -> tuple[cfile.core.Function, cfile.core.Function, cfile.core.Function, cfile.core.Function]:
        attach_fn = _C.function(
            f"ApxNode_Attach_{node_name}",
            "apx_error_t",
            params=[_C.variable("client", _CLIENT_STRUCT, pointer=True)],
        )
        detach_fn = _C.function(f"ApxNode_Detach_{node_name}", "void")
        get_inst_fn = _C.function(
            f"ApxNode_GetNodeInstance_{node_name}",
            _C.type(_NODE_INST_STRUCT, pointer=True),
        )
        is_conn_fn = _C.function(f"ApxNode_IsConnected_{node_name}", "bool")
        return attach_fn, detach_fn, get_inst_fn, is_conn_fn

    def _make_port_count_functions(
        self,
        node_name: str,
        port: ResolvedScalarPort,
    ) -> tuple[cfile.core.Function, cfile.core.Function]:
        is_conn_fn = _C.function(f"ApxNode_IsConnected_{node_name}_{port.name}", "bool")
        get_cnt_fn = _C.function(
            f"ApxNode_GetConnectionCount_{node_name}_{port.name}",
            "apx_port_count_t",
        )
        return is_conn_fn, get_cnt_fn

    def _make_write_function(self, node_name: str, port: ResolvedScalarPort) -> cfile.core.Function:
        return _C.function(
            f"ApxNode_Write_{node_name}_{port.name}",
            "apx_error_t",
            params=[_C.variable("val", port.c_type_name)],
        )

    def _make_read_function(self, node_name: str, port: ResolvedScalarPort) -> cfile.core.Function:
        return _C.function(
            f"ApxNode_Read_{node_name}_{port.name}",
            "apx_error_t",
            params=[_C.variable("val", port.c_type_name, pointer=True)],
        )

    def _make_unpack_helper_function(self, port: ResolvedScalarPort) -> cfile.core.Function:
        return _C.function(
            f"unpack_{port.name}",
            "apx_error_t",
            static=True,
            params=[
                _C.variable("buf", _C.type("uint8_t", const=True), pointer=True),
                _C.variable("size", "apx_size_t"),
                _C.variable("val", port.c_type_name, pointer=True),
            ],
        )

    def _make_dispatch_wrapper_function(self, port: ResolvedScalarPort) -> cfile.core.Function:
        return _C.function(
            f"on_require_port_{port.name}_written",
            "void",
            static=True,
            params=[
                _C.variable("arg", "void", pointer=True),
                _C.variable("data", _C.type("uint8_t", const=True), pointer=True),
                _C.variable("size", "apx_size_t"),
            ],
        )

    def _make_count_handler_function(self, direction: str) -> cfile.core.Function:
        return _C.function(
            f"on_{direction}_port_count_written",
            "void",
            static=True,
            params=[
                _C.variable("arg", "void", pointer=True),
                _C.variable("first_port_id", "apx_port_id_t"),
                _C.variable("num_ports", "apx_size_t"),
            ],
        )

    def _build_node_header(
        self,
        resolved: ResolvedStaticNode,
        types_header_name: str | None,
        header_name: str,
    ) -> cfile.core.Sequence:
        node_name = resolved.name
        guard = make_include_guard(header_name)

        includes = _C.sequence()
        includes.extend(make_section_banner("INCLUDES"))
        if types_header_name is not None:
            includes.append(_C.include_directive(types_header_name))
        includes.append(_C.include_directive("apx/error.h"))
        includes.append(_C.include_directive("apx/types.h"))
        includes.append(_C.include_directive("stdbool.h", sys=True))
        if resolved.node_header_uses_stdint:
            includes.append(_C.include_directive("stdint.h", sys=True))

        body = _C.sequence()
        body.extend(make_section_banner("PUBLIC CONSTANTS AND DATA TYPES"))
        body.append(_C.statement(_CLIENT_STRUCT))
        body.append(_C.statement(_NODE_INST_STRUCT))
        all_ports = (*resolved.provide_ports, *resolved.require_ports)
        if all_ports:
            body.append(_C.blank())
            for port in all_ports:
                body.append(_C.define_directive(_port_id_macro(node_name, port), f"((apx_port_id_t){port.port_id}u)"))

        body.append(_C.blank())
        body.extend(make_section_banner("PUBLIC FUNCTION PROTOTYPES"))
        for fn in self._make_lifecycle_functions(node_name):
            body.append(_C.declaration_statement(fn))

        for port in all_ports:
            body.append(_C.blank())
            is_conn_fn, get_cnt_fn = self._make_port_count_functions(node_name, port)
            body.append(_C.declaration_statement(is_conn_fn))
            body.append(_C.declaration_statement(get_cnt_fn))

        if all_ports:
            body.append(_C.blank())
            for port in resolved.provide_ports:
                body.append(_C.declaration_statement(self._make_write_function(node_name, port)))
            for port in resolved.require_ports:
                body.append(_C.declaration_statement(self._make_read_function(node_name, port)))

        doc = _C.sequence([
            make_file_header(
                header_name,
                f"Generated static APX node API for {node_name}",
                include_version=self._config.include_version,
            ),
        ])
        doc.extend(_C.header_guard(guard, body, extern_c=True, includes=includes))
        return doc

    def _build_node_source(
        self,
        resolved: ResolvedStaticNode,
        header_name: str,
        source_name: str,
        callbacks: ResolvedCallbacks,
    ) -> cfile.core.Sequence:
        for port in (*resolved.provide_ports, *resolved.require_ports):
            if not port.is_scalar:
                raise NotImplementedError(
                    f"Port '{port.name}': arrays, strings, and records are not yet supported in py-apx"
                )
        code = _C.sequence([
            make_file_header(
                source_name,
                f"Generated static APX node implementation ({resolved.name})",
                include_version=self._config.include_version,
            ),
            _C.blank(),
        ])

        # INCLUDES
        code.extend(make_section_banner("INCLUDES"))
        code.append(_C.include_directive(header_name))
        if callbacks.has_any_callback:
            code.append(_C.include_directive(callbacks.cbk_header_name))
        code.append(_C.include_directive("apx/static_node.h"))
        code.append(_C.include_directive("pack.h"))
        code.append(_C.include_directive("stddef.h", sys=True))
        if callbacks.has_any_callback:
            code.append(_C.include_directive("string.h", sys=True))
        code.append(_C.blank())

        # PRIVATE CONSTANTS AND DATA TYPES
        self._append_private_constants(code, resolved)

        # PRIVATE FUNCTION PROTOTYPES
        has_private_fns = bool(resolved.require_ports) or callbacks.has_any_callback
        if has_private_fns:
            code.append(_C.blank())
            code.extend(make_section_banner("PRIVATE FUNCTION PROTOTYPES"))
            for port in resolved.require_ports:
                code.append(_C.declaration_statement(self._make_unpack_helper_function(port)))
            for port in resolved.require_ports:
                if port.port_id in callbacks.require_port_callbacks:
                    code.append(_C.declaration_statement(self._make_dispatch_wrapper_function(port)))
            if callbacks.has_provide_count_handler:
                code.append(_C.declaration_statement(self._make_count_handler_function("provide")))
            if callbacks.has_require_count_handler:
                code.append(_C.declaration_statement(self._make_count_handler_function("require")))

        # PRIVATE VARIABLES
        code.append(_C.blank())
        self._append_private_variables(code, resolved, callbacks)

        # PUBLIC FUNCTIONS
        code.append(_C.blank())
        self._append_public_functions(code, resolved, callbacks)

        # PRIVATE FUNCTIONS
        if has_private_fns:
            code.append(_C.blank())
            self._append_private_functions(code, resolved, callbacks)

        return code

    def _append_private_constants(
        self,
        code: cfile.core.Sequence,
        resolved: ResolvedStaticNode,
    ) -> None:
        node_data = resolved.node_instance.node_data
        code.extend(make_section_banner("PRIVATE CONSTANTS AND DATA TYPES"))
        code.append(_C.define_directive("APX_OUT_PORT_DATA_LEN", f"{node_data.out_size}u"))
        code.append(_C.define_directive("APX_IN_PORT_DATA_LEN", f"{node_data.in_size}u"))
        code.append(_C.blank())
        code.append(_C.define_directive("APX_NUM_PROVIDE_PORTS", f"{len(resolved.provide_ports)}u"))
        code.append(_C.define_directive("APX_NUM_REQUIRE_PORTS", f"{len(resolved.require_ports)}u"))

        for port in resolved.provide_ports:
            code.append(_C.blank())
            code.append(_C.define_directive(_offset_macro(port), f"{port.port_instance.data_offset}u"))
            code.append(_C.define_directive(_length_macro(port), f"{port.port_instance.data_size}u"))

        for port in resolved.require_ports:
            code.append(_C.blank())
            code.append(_C.define_directive(_offset_macro(port), f"{port.port_instance.data_offset}u"))
            code.append(_C.define_directive(_length_macro(port), f"{port.port_instance.data_size}u"))

    def _build_init_data_initializer(
        self,
        ports: tuple[ResolvedScalarPort, ...],
        raw_buffer: bytes,
    ) -> cfile.core.Initializer:
        init_arr = _C.array_initializer()
        for port in ports:
            start = port.port_instance.data_offset
            end = start + port.port_instance.data_size
            hex_bytes = [f"0x{b:02X}u" for b in raw_buffer[start:end]]
            init_arr.add_row(hex_bytes, comment=_format_init_comment(port))
        return init_arr

    def _append_private_variables(
        self,
        code: cfile.core.Sequence,
        resolved: ResolvedStaticNode,
        callbacks: ResolvedCallbacks,
    ) -> None:
        node_data = resolved.node_instance.node_data
        code.extend(make_section_banner("PRIVATE VARIABLES"))

        def_text = node_data.definition_bytes.decode("utf-8")
        def_var = _C.variable("m_definition_text", _C.type("char", const=True), static=True, array=[])
        code.append(_C.declaration_statement(def_var, _C.str_literal(def_text, escape=True, multiline=True)))

        out_bytes = node_data.read_out_snapshot()
        emit_provide_arr = bool(resolved.provide_ports) and not (
            self._config.omit_zero_init_data and all(b == 0 for b in out_bytes)
        )
        if emit_provide_arr:
            code.append(_C.blank())
            p_var = _C.variable(
                "m_provide_init_data",
                _C.type("uint8_t", const=True),
                static=True,
                array="APX_OUT_PORT_DATA_LEN",
            )
            p_init = self._build_init_data_initializer(resolved.provide_ports, out_bytes)
            code.append(_C.declaration_statement(p_var, p_init))

        in_bytes = node_data.read_in_snapshot()
        emit_require_arr = bool(resolved.require_ports) and not (
            self._config.omit_zero_init_data and all(b == 0 for b in in_bytes)
        )
        if emit_require_arr:
            code.append(_C.blank())
            r_var = _C.variable(
                "m_require_init_data",
                _C.type("uint8_t", const=True),
                static=True,
                array="APX_IN_PORT_DATA_LEN",
            )
            r_init = self._build_init_data_initializer(resolved.require_ports, in_bytes)
            code.append(_C.declaration_statement(r_var, r_init))

        use_u32_offsets = node_data.in_size > 65535
        if resolved.require_ports:
            code.append(_C.blank())
            offset_elem_type = "uint32_t" if use_u32_offsets else "uint16_t"
            off_var = _C.variable(
                "m_require_port_offsets",
                _C.type(offset_elem_type, const=True),
                static=True,
                array="APX_NUM_REQUIRE_PORTS + 1u",
            )
            offset_items = [_offset_macro(p) for p in resolved.require_ports] + ["APX_IN_PORT_DATA_LEN"]
            code.append(_C.declaration_statement(off_var, _C.array_initializer(offset_items)))

        if callbacks.has_require_dispatch:
            code.append(_C.blank())
            disp_var = _C.variable(
                "m_require_port_dispatch",
                "apx_static_require_port_dispatch_func_t",
                static=True,
                pointer=True,
                const=True,
                array="APX_NUM_REQUIRE_PORTS",
            )
            use_comments = len(resolved.require_ports) > 1 or (
                len(callbacks.require_port_callbacks) < len(resolved.require_ports)
            )
            disp_items: list[str | cfile.core.InitializerEntry] = []
            for port in resolved.require_ports:
                if port.port_id in callbacks.require_port_callbacks:
                    fn_name = f"on_require_port_{port.name}_written"
                    disp_items.append(
                        _C.init_entry(fn_name, comment=str(port.port_id)) if use_comments else fn_name
                    )
                else:
                    disp_items.append(_C.init_entry("NULL", comment=f"{port.port_id}: {port.name} (polled)"))
            code.append(_C.declaration_statement(disp_var, _C.array_initializer(disp_items)))

        code.append(_C.blank())
        desc_init = _C.struct_initializer([
            _C.str_literal(resolved.name),
            1,
            3,
            "(uint8_t const *)&m_definition_text[0]",
            "(apx_size_t)(sizeof(m_definition_text) - 1u)",
            "NULL",
            "0u",
            "0u",
            False,
            _C.array_initializer(["0u"], multiline=False),
            "RMF_SIGNATURE_TYPE_NONE",
            _C.array_initializer(["0u"], multiline=False),
            "APX_NUM_PROVIDE_PORTS",
            "&m_provide_init_data[0]" if emit_provide_arr else "NULL",
            "APX_OUT_PORT_DATA_LEN",
            "APX_NUM_REQUIRE_PORTS",
            "&m_require_init_data[0]" if emit_require_arr else "NULL",
            "APX_IN_PORT_DATA_LEN",
            "&m_require_port_offsets[0]" if (resolved.require_ports and not use_u32_offsets) else "NULL",
            "&m_require_port_offsets[0]" if (resolved.require_ports and use_u32_offsets) else "NULL",
        ])
        desc_var = _C.variable("m_node_desc", "apx_static_node_desc_t", static=True, const=True)
        code.append(_C.declaration_statement(desc_var, desc_init))

        code.append(_C.blank())
        m_node_var = _C.variable("m_node", _NODE_INST_STRUCT, static=True, pointer=True)
        code.append(_C.declaration_statement(m_node_var, "NULL"))

    def _append_public_functions(
        self,
        code: cfile.core.Sequence,
        resolved: ResolvedStaticNode,
        callbacks: ResolvedCallbacks,
    ) -> None:
        node_name = resolved.name
        code.extend(make_section_banner("PUBLIC FUNCTIONS"))

        attach_fn, detach_fn, get_inst_fn, is_conn_fn = self._make_lifecycle_functions(node_name)

        attach_body = _C.sequence([
            _C.if_statement(
                "client == NULL",
                _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
            ),
        ])
        if callbacks.has_any_callback:
            attach_body.append(_C.declaration_statement(_C.variable("handlers", "apx_static_node_handlers_t")))
            attach_body.append(_C.statement(_C.fn_call("memset", ["&handlers", "0", "sizeof(handlers)"])))
            if callbacks.has_require_dispatch:
                attach_body.append(
                    _C.statement(_C.assignment("handlers.require_port_dispatch", "&m_require_port_dispatch[0]"))
                )
            if callbacks.has_provide_count_handler:
                attach_body.append(
                    _C.statement(
                        _C.assignment("handlers.on_provide_port_count_written", "on_provide_port_count_written")
                    )
                )
            if callbacks.has_require_count_handler:
                attach_body.append(
                    _C.statement(
                        _C.assignment("handlers.on_require_port_count_written", "on_require_port_count_written")
                    )
                )
            handlers_arg = "&handlers"
        else:
            handlers_arg = "NULL"
        attach_body.append(
            _C.return_statement(
                _C.fn_call("apx_client_attach_static_node", ["client", "&m_node_desc", handlers_arg, "&m_node"])
            )
        )
        code.append(_C.declaration(attach_fn, attach_body))

        code.append(_C.blank())
        code.append(_C.declaration(detach_fn, _C.sequence([_C.statement(_C.assignment("m_node", "NULL"))])))

        code.append(_C.blank())
        code.append(_C.declaration(get_inst_fn, _C.sequence([_C.return_statement("m_node")])))

        code.append(_C.blank())
        code.append(
            _C.declaration(
                is_conn_fn,
                _C.sequence([_C.return_statement(_C.fn_call("apx_static_node_is_connected", ["m_node"]))]),
            )
        )

        for port in (*resolved.provide_ports, *resolved.require_ports):
            self._append_port_count_definitions(code, node_name, port)

        for port in resolved.provide_ports:
            code.append(_C.blank())
            code.append(self._build_write_definition(node_name, port))

        for port in resolved.require_ports:
            code.append(_C.blank())
            code.append(self._build_read_definition(node_name, port))

    def _append_port_count_definitions(
        self,
        code: cfile.core.Sequence,
        node_name: str,
        port: ResolvedScalarPort,
    ) -> None:
        port_is_conn_fn, port_get_cnt_fn = self._make_port_count_functions(node_name, port)
        runtime_cnt_fn = (
            "apx_static_node_get_provide_port_connection_count"
            if port.is_provide
            else "apx_static_node_get_require_port_connection_count"
        )

        code.append(_C.blank())
        code.append(
            _C.declaration(
                port_is_conn_fn,
                _C.sequence([_C.return_statement(f"{port_get_cnt_fn.name}() > 0u")]),
            )
        )

        code.append(_C.blank())
        code.append(
            _C.declaration(
                port_get_cnt_fn,
                _C.sequence([
                    _C.return_statement(_C.fn_call(runtime_cnt_fn, ["m_node", _port_id_macro(node_name, port)])),
                ]),
            )
        )

    def _build_write_definition(
        self,
        node_name: str,
        port: ResolvedScalarPort,
    ) -> cfile.core.Declaration:
        fn = self._make_write_function(node_name, port)
        len_macro = _length_macro(port)
        off_macro = _offset_macro(port)

        body = _C.sequence([
            _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
        ])
        if port.limits is not None and port.limits.needs_runtime_check:
            body.append(
                _C.if_statement(
                    _build_range_condition("val", port.limits),
                    _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                )
            )

        buf_var = _C.variable("buf", "uint8_t", array=len_macro)
        body.append(_C.declaration_statement(buf_var))
        if port.wire_spec.c_type == "bool":
            body.append(_C.statement(_C.assignment("buf[0]", "val ? 1u : 0u")))
        elif port.wire_spec.pack_fn is None:
            body.append(_C.statement(_C.assignment("buf[0]", "val")))
        else:
            body.append(_C.statement(_C.fn_call(port.wire_spec.pack_fn, ["&buf[0]", "val"])))

        body.append(
            _C.return_statement(
                _C.fn_call(
                    "apx_static_node_write_provide_data",
                    ["m_node", off_macro, "&buf[0]", "sizeof(buf)"],
                )
            )
        )
        return _C.declaration(fn, body)

    def _build_read_definition(
        self,
        node_name: str,
        port: ResolvedScalarPort,
    ) -> cfile.core.Declaration:
        fn = self._make_read_function(node_name, port)
        len_macro = _length_macro(port)
        off_macro = _offset_macro(port)
        buf_var = _C.variable("buf", "uint8_t", array=len_macro)
        rc_var = _C.variable("rc", "apx_error_t", const=True)

        body = _C.sequence([
            _C.if_statement("val == NULL", _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")])),
            _C.if_statement("m_node == NULL", _C.sequence([_C.return_statement("APX_NULL_PTR_ERROR")])),
            _C.declaration_statement(buf_var),
            _C.declaration_statement(
                rc_var,
                _C.fn_call(
                    "apx_static_node_read_require_data",
                    ["m_node", off_macro, "&buf[0]", "sizeof(buf)"],
                ),
            ),
            _C.if_statement("rc != APX_NO_ERROR", _C.sequence([_C.return_statement("rc")])),
            _C.return_statement(_C.fn_call(f"unpack_{port.name}", ["&buf[0]", "sizeof(buf)", "val"])),
        ])
        return _C.declaration(fn, body)

    def _append_private_functions(
        self,
        code: cfile.core.Sequence,
        resolved: ResolvedStaticNode,
        callbacks: ResolvedCallbacks,
    ) -> None:
        code.extend(make_section_banner("PRIVATE FUNCTIONS"))
        emitted_any = False
        for port in resolved.require_ports:
            if emitted_any:
                code.append(_C.blank())
            code.append(self._build_unpack_helper_definition(port))
            emitted_any = True

        for port in resolved.require_ports:
            cbk_name = callbacks.require_port_callbacks.get(port.port_id)
            if cbk_name is not None:
                if emitted_any:
                    code.append(_C.blank())
                code.append(self._build_dispatch_wrapper_definition(resolved.name, port, cbk_name, callbacks))
                emitted_any = True

        if callbacks.has_provide_count_handler:
            if emitted_any:
                code.append(_C.blank())
            code.append(
                self._build_count_handler_definition(
                    resolved.name,
                    "provide",
                    resolved.provide_ports,
                    callbacks.provide_count_per_port,
                    callbacks.provide_count_node_wide,
                )
            )
            emitted_any = True

        if callbacks.has_require_count_handler:
            if emitted_any:
                code.append(_C.blank())
            code.append(
                self._build_count_handler_definition(
                    resolved.name,
                    "require",
                    resolved.require_ports,
                    callbacks.require_count_per_port,
                    callbacks.require_count_node_wide,
                )
            )

    def _build_dispatch_wrapper_definition(
        self,
        node_name: str,
        port: ResolvedScalarPort,
        cbk_name: str,
        callbacks: ResolvedCallbacks,
    ) -> cfile.core.Declaration:
        fn = self._make_dispatch_wrapper_function(port)
        val_var = _C.variable("val", port.c_type_name)
        rc_var = _C.variable("rc", "apx_error_t", const=True)
        if_stmt = _C.if_statement(
            "rc == APX_NO_ERROR",
            _C.sequence([_C.statement(_C.fn_call(cbk_name, ["val"]))]),
        )
        if callbacks.on_read_error_cbk is not None:
            if_stmt.else_branch(
                _C.sequence([
                    _C.statement(_C.fn_call(callbacks.on_read_error_cbk, [_port_id_macro(node_name, port), "rc"]))
                ])
            )
        body = _C.sequence([
            _C.statement("(void)arg"),
            _C.declaration_statement(val_var, _zero_init_literal(port)),
            _C.declaration_statement(rc_var, _C.fn_call(f"unpack_{port.name}", ["data", "size", "&val"])),
            if_stmt,
        ])
        return _C.declaration(fn, body)

    def _build_count_handler_definition(  # pylint: disable=too-many-arguments, too-many-positional-arguments
        self,
        node_name: str,
        direction: str,
        ports: tuple[ResolvedScalarPort, ...],
        per_port_map: dict[int, str],
        node_wide_cbk: str | None,
    ) -> cfile.core.Declaration:
        fn = self._make_count_handler_function(direction)
        getter_fn = f"apx_static_node_get_{direction}_port_connection_count"
        loop_body = _C.sequence([
            _C.declaration_statement(_C.variable("port_id", "apx_port_id_t", const=True), "first_port_id + i"),
            _C.declaration_statement(
                _C.variable("count", "apx_port_count_t", const=True),
                _C.fn_call(getter_fn, ["m_node", "port_id"]),
            ),
        ])
        if node_wide_cbk is not None:
            loop_body.append(_C.statement(_C.fn_call(node_wide_cbk, ["port_id", "count"])))
        else:
            active_ports = [port for port in ports if port.port_id in per_port_map]
            if len(active_ports) == 1:
                port = active_ports[0]
                loop_body.append(
                    _C.if_statement(
                        f"port_id == {_port_id_macro(node_name, port)}",
                        _C.sequence([_C.statement(_C.fn_call(per_port_map[port.port_id], ["count"]))]),
                    )
                )
            else:
                cases = _C.sequence()
                for port in active_ports:
                    cases.append(_C.switch_label(_port_id_macro(node_name, port)))
                    cases.append(_C.statement(_C.fn_call(per_port_map[port.port_id], ["count"])))
                    cases.append(_C.break_statement())
                cases.append(_C.switch_default())
                cases.append(_C.break_statement())
                loop_body.append(_C.switch_statement("port_id", cases))

        body = _C.sequence([
            _C.statement("(void)arg"),
            _C.for_loop("apx_size_t i = 0u", "i < num_ports", "++i", loop_body),
        ])
        return _C.declaration(fn, body)

    def _build_unpack_helper_definition(self, port: ResolvedScalarPort) -> cfile.core.Declaration:
        fn = self._make_unpack_helper_function(port)
        len_macro = _length_macro(port)
        if port.wire_spec.c_type == "bool":
            unpack_expr = "(buf[0] != 0u)"
        elif port.wire_spec.unpack_fn is None:
            unpack_expr = "buf[0]"
        else:
            unpack_expr = f"{port.wire_spec.unpack_fn}(&buf[0])"

        body = _C.sequence([
            _C.if_statement(
                f"(buf == NULL) || (val == NULL) || (size < {len_macro})",
                _C.sequence([_C.return_statement("APX_INVALID_ARGUMENT_ERROR")]),
            ),
        ])
        if port.limits is not None and port.limits.needs_runtime_check:
            parsed_var = _C.variable("parsed", port.c_type_name, const=True)
            body.append(_C.declaration_statement(parsed_var, unpack_expr))
            body.append(
                _C.if_statement(
                    _build_range_condition("parsed", port.limits),
                    _C.sequence([_C.return_statement("APX_VALUE_RANGE_ERROR")]),
                )
            )
            body.append(_C.statement(_C.assignment("*val", "parsed")))
        else:
            body.append(_C.statement(_C.assignment("*val", unpack_expr)))

        body.append(_C.return_statement("APX_NO_ERROR"))
        return _C.declaration(fn, body)
